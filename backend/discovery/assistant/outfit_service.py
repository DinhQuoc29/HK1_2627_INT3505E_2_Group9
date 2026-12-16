"""Assemble and revise saved outfits from ranked catalog listings."""

import re
from itertools import product as combinations

from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Inventory, Product
from backend.commerce.catalog.queries import product_summary, product_summary_query
from backend.commerce.catalog.schemas import ProductSummary

from . import service
from .interpreter import OutfitDirection, SearchIntent
from .schemas import AssistantReply, Outfit, OutfitBrief, OutfitPiece


FORMAL = re.compile(r"\b(?:wedding|office|interview|formal|business|ceremony|gala|cocktail|funeral|church|"
                    r"graduation|conference|dinner party|black tie|smart casual)\b")


def _formal(brief: OutfitBrief) -> bool:
    return FORMAL.search(" ".join(filter(None, (brief.occasion, brief.style, brief.activities))).lower()) is not None


def _subtotal(pieces: list[OutfitPiece]) -> int:
    return sum(int(piece.product.unit_price_vnd) for piece in pieces)


def _assemble(
    direction: OutfitDirection, candidates: list[list[ProductSummary]], budget: int,
    excluded_set: frozenset[str] | None = None,
) -> Outfit:
    priorities = [index for index, piece in enumerate(direction.pieces) if piece.priority == "hero"]
    priorities.extend(index for index, piece in enumerate(direction.pieces) if piece.priority == "supporting")
    weights = [2 if piece.priority == "hero" else 1 for piece in direction.pieces]
    targets = [budget * weight // sum(weights) for weight in weights]
    hero_count = weights.count(2)
    best_score = None
    best = []
    for combination in combinations(*(list(enumerate(items)) + [(len(items), None)] for items in candidates)):
        pieces = [
            OutfitPiece(role=plan.role, product=item)
            for plan, (_, item) in zip(direction.pieces, combination, strict=True) if item is not None
        ]
        ids = frozenset(piece.product.id for piece in pieces)
        subtotal = _subtotal(pieces)
        if len(ids) != len(pieces) or subtotal > budget or ids == excluded_set:
            continue
        ranks = tuple(combination[index][0] for index in priorities)
        over_target = sum(max(0, int(item.unit_price_vnd) - target)
                          for (_, item), target in zip(combination, targets, strict=True) if item is not None)
        score = (-len(pieces), ranks[:hero_count], over_target, ranks[hero_count:], subtotal, tuple(sorted(ids)))
        if best_score is None or score < best_score:
            best_score, best = score, pieces
    roles = {piece.role for piece in best}
    return Outfit(option="A", title=direction.title, pieces=best, subtotal_vnd=str(_subtotal(best)),
                  missing=[piece.role for piece in direction.pieces if piece.role not in roles])


def _current_pieces(session: Session, pieces: list[OutfitPiece]) -> list[OutfitPiece]:
    rows = session.execute(product_summary_query().where(
        Product.id.in_([int(piece.product.id) for piece in pieces]),
        Product.status == "active", Inventory.quantity > 0,
    ))
    current = {str(row[0].id): product_summary(*row) for row in rows}
    return [OutfitPiece(role=piece.role, product=current[piece.product.id])
            for piece in pieces if piece.product.id in current]


def _curate(session: Session, brief: OutfitBrief, directions: list[OutfitDirection]) -> AssistantReply:
    budget = brief.total_budget_vnd
    assert budget is not None
    searches = {}
    for direction in directions:
        for piece in direction.pieces:
            search = (piece.query, piece.product_type)
            if search not in searches:
                suggestions, _ = service.rank_suggestions(session, piece.query, budget, include_affordable=True,
                                                         product_type=piece.product_type, formal=_formal(brief))
                searches[search] = [suggestion.product for suggestion in suggestions]

    # Prices and availability can change during any of the ranking calls.
    session.rollback()
    current = {piece.product.id: piece.product for piece in _current_pieces(session, [
        OutfitPiece(role="candidate", product=item)
        for results in searches.values() for item in results
    ])}
    complete = []
    partial = []
    for direction in directions:
        shortlist = [[current[item.id] for item in searches[piece.query, piece.product_type] if item.id in current]
                     for piece in direction.pieces]
        excluded = frozenset(piece.product.id for piece in complete[0].pieces) if complete else None
        result = _assemble(direction, shortlist, budget, excluded)
        if not result.missing:
            complete.append(result.model_copy(update={"option": "B" if complete else "A"}))
        elif result.pieces:
            partial.append(result)

    if complete:
        hero_roles = list(dict.fromkeys(piece.role for direction in directions for piece in direction.pieces
                                        if piece.priority == "hero"))
        message = (f"I found {len(complete)} {'outfit' if len(complete) == 1 else 'outfits'} "
                   f"within your {budget:,} VND total budget.")
        if hero_roles:
            message += f" I gave these pieces more budget flexibility: {', '.join(hero_roles)}."
        return AssistantReply(message=message, outfit_brief=brief, outfits=complete)
    best = min(partial, key=lambda outfit: (-len(outfit.pieces), int(outfit.subtotal_vnd)), default=None)
    if best is not None:
        return AssistantReply(
            message="I found a partial outfit within budget. The remaining pieces are listed below.",
            outfit_brief=brief, outfits=[best],
        )
    return AssistantReply(message="I couldn't find any matching pieces within your budget.", outfit_brief=brief)


def _swap(session: Session, outfit: Outfit, brief: OutfitBrief, intent: SearchIntent) -> AssistantReply:
    budget = brief.total_budget_vnd
    assert budget is not None and intent.query is not None
    outgoing = next((piece for piece in outfit.pieces if piece.role == intent.role), None)
    if outgoing is None and intent.role not in outfit.missing:
        return AssistantReply(message="Which piece in the outfit should I replace?", needs_clarification=True)
    kept = [piece for piece in outfit.pieces if piece.role != intent.role]
    current = _current_pieces(session, kept)
    remaining = budget - _subtotal(current)
    changed_message = "The remaining pieces are no longer available together within budget. Should I find alternatives?"
    if len(current) != len(kept) or remaining < 0:
        return AssistantReply(message=changed_message, needs_clarification=True)
    if remaining == 0:
        return AssistantReply(message="The pieces you're keeping use the full budget. Should I look for alternatives?",
                              needs_clarification=True)
    excluded = {int(piece.product.id) for piece in outfit.pieces}
    # A replacement keeps the audience of the pieces that stay, even when the request omits it.
    suggestions, _ = service.rank_suggestions(session, intent.query, remaining, excluded=excluded,
                                             product_type=intent.product_type, required_feature=intent.required_feature,
                                             formal=_formal(brief),
                                             audience=service.audience_of([piece.product.name for piece in current]))
    session.rollback()
    current = _current_pieces(session, kept)
    if len(current) != len(kept) or _subtotal(current) >= budget:
        return AssistantReply(message=changed_message, needs_clarification=True)
    assert intent.role is not None
    replacements = _current_pieces(session, [OutfitPiece(role=intent.role, product=item.product) for item in suggestions])
    replacement = next((item for item in replacements if int(item.product.unit_price_vnd) + _subtotal(current) <= budget),
                       None)
    if replacement is None:
        return AssistantReply(message="I couldn't find a replacement that fits the remaining budget.")
    by_role = {piece.role: piece for piece in [*current, replacement]}
    roles = [piece.role for piece in outfit.pieces] + ([intent.role] if outgoing is None else [])
    pieces = [by_role[role] for role in roles]
    updated = Outfit(option="A", title=outfit.title, pieces=pieces, subtotal_vnd=str(_subtotal(pieces)),
                     missing=[role for role in outfit.missing if role != intent.role])
    return AssistantReply(message=f"I updated the {intent.role} and kept the other pieces.",
                          outfit_brief=brief, outfits=[updated])


def build_outfit_reply(session: Session, intent: SearchIntent, context: dict | None) -> AssistantReply:
    if intent.action == "curate":
        assert intent.outfit_brief is not None and intent.directions is not None
        return _curate(session, intent.outfit_brief, intent.directions)
    if context is None or context["brief"] is None:
        return AssistantReply(message="Tell me the occasion and your total budget to start an outfit.",
                              needs_clarification=True)
    saved = next((outfit for outfit in context["outfits"] if outfit["option"] == intent.option), None)
    if saved is None:
        return AssistantReply(message="Which outfit would you like to use?", needs_clarification=True)
    brief = OutfitBrief.model_validate(context["brief"])
    outfit = Outfit.model_validate(saved)
    if intent.action == "swap":
        return _swap(session, outfit, brief, intent)
    if intent.action == "style":
        assert intent.advice is not None
        return AssistantReply(message=intent.advice)

    current = _current_pieces(session, outfit.pieces)
    budget = brief.total_budget_vnd
    if len(current) != len(outfit.pieces):
        return AssistantReply(message="A piece is no longer in stock. Ask me to find a replacement.")
    if budget is None or _subtotal(current) > budget:
        return AssistantReply(message="Current prices put this outfit over budget. Ask me to find a cheaper piece.")
    reviewed = outfit.model_copy(update={"option": "A", "pieces": current, "subtotal_vnd": str(_subtotal(current))})
    message = ("This outfit is still missing pieces. You can review the items found so far."
               if outfit.missing else "These pieces are in stock and within budget before shipping. "
               "Follow each garment's care label.")
    return AssistantReply(message=message, outfit_brief=brief, outfits=[reviewed])
