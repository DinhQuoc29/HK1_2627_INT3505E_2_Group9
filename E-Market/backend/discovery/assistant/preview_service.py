"""Generate buyer-owned outfit previews from saved catalog photos."""

import base64
import json
import os
import re
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.app.rate_limit import rate_limit
from backend.commerce.accounts.authentication import BUYER, SESSION
from backend.discovery.similar_products.images import ImageDownloadError, ImageFetcher, UnusableImage, decode_image

from .models import AssistantExchange, AssistantOutfitPreview, AssistantSession
from .schemas import ExchangeID

MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
MANNEQUIN = Path(__file__).with_name("assets") / "mannequin.png"
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
PREVIEW_PATH = "/sessions/{session_id}/exchanges/{exchange_id}/outfits/{option}/preview"
PRIVATE_HEADERS = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}

router = APIRouter(prefix="/api/v1/assistant", tags=["Shopping assistant"])


class OutfitPreviewResponse(BaseModel):
    image_base64: str
    media_type: Literal["image/jpeg"] = "image/jpeg"


def _response(image: bytes) -> OutfitPreviewResponse:
    return OutfitPreviewResponse(image_base64=base64.b64encode(image).decode("ascii"))


def _owned_outfit(db: Session, buyer_id: int, session_id: UUID, exchange_id: int, option: str) -> dict:
    reply = db.scalar(
        select(AssistantExchange.reply)
        .join(AssistantSession, AssistantSession.id == AssistantExchange.session_id)
        .where(
            AssistantExchange.id == exchange_id,
            AssistantExchange.session_id == session_id,
            AssistantSession.buyer_id == buyer_id,
            AssistantExchange.status == "completed",
        )
    )
    if reply is not None:
        for outfit in reply.get("outfits") or []:
            if outfit["option"] == option:
                return outfit
    raise HTTPException(404, "Outfit not found.")


def _multipart_reference(payload: bytes) -> bytes:
    with decode_image(payload) as image:
        image.thumbnail((511, 511))
        output = BytesIO()
        image.save(output, "JPEG", quality=92)
        return output.getvalue()


def generate_image(references: list[str]) -> bytes:
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{32}", account) or not token:
        raise HTTPException(503, "Mannequin previews are not configured.")

    try:
        fetcher = ImageFetcher()
        images = [_multipart_reference(MANNEQUIN.read_bytes())]
        images.extend(_multipart_reference(fetcher.fetch(url)) for url in references)
    except UnusableImage:
        raise HTTPException(409, "A catalog photo cannot be used for this preview.") from None
    except (ImageDownloadError, OSError):
        raise HTTPException(503, "A reference photo is temporarily unavailable. Try again.") from None

    files = {
        f"input_image_{index}": (f"reference_{index}.jpg", image, "image/jpeg")
        for index, image in enumerate(images)
    }
    prompt = (
        "Create one full-length studio outfit preview. Keep the inanimate mannequin and neutral backdrop "
        "from image 0. Dress the mannequin in the exact clothing and accessories in the remaining images, "
        "preserving the garment types, colors and patterns. Show each piece clearly. "
        "Keep the whole mannequin and its shoes visible in a single view. No people or captions."
    )
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}"
    try:
        with httpx.stream(
            "POST", url, headers={"Authorization": f"Bearer {token}"}, files=files,
            data={"prompt": prompt, "width": "768", "height": "1024"},
            timeout=httpx.Timeout(30, connect=5),
        ) as provider:
            if provider.status_code == 429:
                raise HTTPException(429, "Preview quota reached. Try again later.")
            provider.raise_for_status()
            body = bytearray()
            for chunk in provider.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ValueError("Preview response exceeds the size limit")
            if provider.headers.get("content-type", "").startswith("image/"):
                payload = bytes(body)
            else:
                result = json.loads(body)["result"]
                payload = base64.b64decode(result["image"], validate=True)
        if len(payload) > MAX_IMAGE_BYTES:
            raise ValueError("Generated image exceeds the size limit")
        with decode_image(payload) as image:
            image.thumbnail((768, 1024))
            output = BytesIO()
            image.save(output, "JPEG", quality=90)
            return output.getvalue()
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError):
        raise HTTPException(503, "Mannequin preview generation failed. Try again.") from None


@router.get(
    PREVIEW_PATH, operation_id="getAssistantOutfitPreview",
    responses={200: {"headers": PRIVATE_HEADERS}, 404: {"description": "Outfit or saved preview not found"}},
)
def get_preview(
    session_id: UUID, exchange_id: ExchangeID, option: Literal["A", "B"], buyer: BUYER, session: SESSION,
) -> OutfitPreviewResponse:
    _owned_outfit(session, buyer.user_id, session_id, int(exchange_id), option)
    saved = session.get(AssistantOutfitPreview, (int(exchange_id), option))
    if saved is None:
        raise HTTPException(404, "No saved preview for this outfit.")
    return _response(saved.image)


@router.post(
    PREVIEW_PATH, operation_id="createAssistantOutfitPreview",
    dependencies=[Depends(rate_limit("assistant_preview", 5))],
    responses={
        200: {"headers": PRIVATE_HEADERS},
        404: {"description": "Outfit not found"},
        409: {"description": "Outfit does not have all the necessary catalog photos"},
        429: {"description": "Preview rate limit or provider quota reached"},
        503: {"description": "Mannequin preview temporarily unavailable"},
    },
)
def create_preview(
    session_id: UUID, exchange_id: ExchangeID, option: Literal["A", "B"], buyer: BUYER, session: SESSION,
) -> OutfitPreviewResponse:
    source_id = int(exchange_id)
    outfit = _owned_outfit(session, buyer.user_id, session_id, source_id, option)
    saved = session.get(AssistantOutfitPreview, (source_id, option))
    if saved is not None:
        return _response(saved.image)

    references = [piece["product"]["primary_image_url"] for piece in outfit["pieces"]]
    if outfit["missing"] or not 1 <= len(references) <= 3 or not all(references):
        raise HTTPException(409, "A complete outfit with catalog photos is required for this preview.")

    # Release the read transaction before contacting the image provider.
    session.rollback()
    generated = generate_image(references)
    if not 1 <= len(generated) <= MAX_IMAGE_BYTES:
        raise HTTPException(503, "The generated preview exceeds the size limit.")
    image = session.scalar(
        insert(AssistantOutfitPreview)
        .values(exchange_id=source_id, option=option, image=generated)
        .on_conflict_do_nothing()
        .returning(AssistantOutfitPreview.image)
    )
    if image is None:
        image = session.get(AssistantOutfitPreview, (source_id, option)).image
    session.commit()
    return _response(image)
