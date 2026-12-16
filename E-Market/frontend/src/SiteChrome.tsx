import { useEffect, useState } from "react";
import { fetchBuyerCart, type Cart } from "./api/cart";
import { fetchNotifications } from "./api/notifications";
import type { SearchFilters } from "./api/search";
import type { AccountState } from "./buyer/BuyerAccount";
import { SearchBar } from "./buyer/SearchBar";
import { Icon, StorefrontSymbol, type IconName } from "./icons";

export function SiteHeader({ path, account, query, filters }: {
  path: string;
  account: AccountState;
  query: string;
  filters: SearchFilters;
}) {
  return (
    <header className="site-header">
      <div className="shell header-row">
        <SiteBrand />
        <SearchBar query={query} filters={filters} buyerId={account.status === "signed_in" ? account.buyer.id : undefined} />
        <nav className="account-nav" aria-label="Primary navigation">
          <NavLink path={path} href="/popular" icon="flame" label="Popular" />
          <NavLink path={path} href="/assistant" icon="sparkle" label="Assistant" />
          {account.status === "signed_in" && account.buyer.role === "seller" ? (
            <><NavLink path={path} href="/seller" icon="store" label="Seller center" />
              <NavLink path={path} href="/orders" icon="receipt" label="Orders" />
              <CartNavLink path={path} buyerId={account.buyer.id} />
              <NotificationNavLink path={path} userId={account.buyer.id} />
              <NavLink path={path} href="/account" icon="user" label={firstName(account.buyer.full_name)} /></>
          ) : account.status === "signed_in" && account.buyer.role === "admin" ? (
            <><NavLink path={path} href="/admin" icon="shield" label="Admin" /><NotificationNavLink path={path} userId={account.buyer.id} /><NavLink path={path} href="/account" icon="user" label={firstName(account.buyer.full_name)} /></>
          ) : account.status === "signed_in" ? (
            <><NavLink path={path} href="/recommended" icon="heart" label="For you" /><NavLink path={path} href="/orders" icon="receipt" label="Orders" />
              <CartNavLink path={path} buyerId={account.buyer.id} /><NotificationNavLink path={path} userId={account.buyer.id} />
              <NavLink path={path} href="/account" icon="user" label={firstName(account.buyer.full_name)} /></>
          ) : <><NavLink path={path} href="/cart" icon="cart" label="Cart" />
            {account.status !== "loading" && <a className="nav-cta" href="/sign-in">Sign in</a>}</>}
        </nav>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="shell footer-grid">
        <div>
          <SiteBrand />
          <p>A multi-shop marketplace with hybrid search, personal recommendations, and a shopping assistant.</p>
        </div>
        <div><h2>Shop</h2><a href="/catalog">All products</a><a href="/popular">Popular</a><a href="/assistant">Shopping assistant</a></div>
        <div><h2>Account</h2><a href="/orders">My orders</a><a href="/notifications">Notifications</a><a href="/cart">Cart</a><a href="/account">My account</a></div>
        <div><h2>Business</h2><a href="/seller">Seller center</a><a href="/admin">Admin console</a><a href="/api/v1/health">API status</a></div>
      </div>
      <div className="footer-bottom"><p className="shell">© 2026 E-Market · Group 9 · INT3505E_2. COD is tracked manually; VNPay sandbox requires test credentials.</p></div>
    </footer>
  );
}

function SiteBrand() {
  return (
    <a className="site-name" href="/catalog" aria-label="E-Market home">
      <span className="logo-mark"><StorefrontSymbol name="shopping_bag" size={20} /></span>
      <span>E-Market</span>
    </a>
  );
}

const NAV_SYMBOLS: Partial<Record<IconName, string>> = {
  flame: "local_fire_department",
  sparkle: "auto_awesome",
  cart: "shopping_cart",
};

function firstName(name: string) {
  return name.trim().split(/\s+/)[0] || "Account";
}

function NavLink({ path, href, icon, label }: { path: string; href: string; icon: IconName; label: string }) {
  const current = path === href || path.startsWith(`${href}/`);
  const symbol = NAV_SYMBOLS[icon];
  return (
    <a href={href} className="nav-link" aria-label={label} aria-current={current ? "page" : undefined}>
      {symbol ? <StorefrontSymbol name={symbol} /> : <Icon name={icon} />}
      <span className="nav-label">{label}</span>
    </a>
  );
}

function CartNavLink({ path, buyerId }: { path: string; buyerId: string }) {
  const [count, setCount] = useState<number>();
  const current = path === "/cart" || path.startsWith("/cart/");

  useEffect(() => {
    let active = true;
    let cartChanged = false;
    const update = (cart: Cart) => {
      if (!active) return;
      setCount(cart.groups.reduce((sum, group) => sum + group.items.reduce((items, item) => items + item.quantity, 0), 0));
    };
    const handleUpdate = (event: Event) => {
      const cart = (event as CustomEvent<Cart>).detail;
      if (cart) {
        cartChanged = true;
        update(cart);
      }
    };
    window.addEventListener("emarket:cart-updated", handleUpdate);
    void fetchBuyerCart(buyerId).then(
      (cart) => { if (!cartChanged) update(cart); },
      () => { if (active && !cartChanged) setCount(undefined); },
    );
    return () => {
      active = false;
      window.removeEventListener("emarket:cart-updated", handleUpdate);
    };
  }, [buyerId]);

  return (
    <a href="/cart" className="nav-link" aria-label="Cart" aria-current={current ? "page" : undefined}>
      <StorefrontSymbol name="shopping_cart" /><span className="nav-label">Cart</span>
      {count !== undefined && count > 0 && <span className="cart-count" role="status" aria-label={`${count} items in cart`}>{count}</span>}
    </a>
  );
}

function NotificationNavLink({ path, userId }: { path: string; userId: string }) {
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    let active = true;
    const refresh = () => { void fetchNotifications(userId).then(
      (page) => { if (active) setUnread(page.unread_count); },
      () => { if (active) setUnread(0); },
    ); };
    refresh();
    const interval = window.setInterval(refresh, 30000);
    window.addEventListener("emarket:notifications-updated", refresh);
    return () => { active = false; window.clearInterval(interval); window.removeEventListener("emarket:notifications-updated", refresh); };
  }, [userId, path]);
  return <a href="/notifications" className="nav-link" aria-label={`Notifications${unread ? `, ${unread} unread` : ""}`}
    aria-current={path === "/notifications" ? "page" : undefined}>
    <Icon name="bell" /><span className="nav-label">Notifications</span>
    {unread > 0 && <span className="cart-count" role="status">{unread}</span>}
  </a>;
}
