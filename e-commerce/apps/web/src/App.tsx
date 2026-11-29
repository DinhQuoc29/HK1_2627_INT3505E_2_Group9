import { GoogleOAuthProvider } from '@react-oauth/google'
import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import AccountPage from './buyer/AccountPage'
import BuyerHomePage from './buyer/BuyerHomePage'
import CatalogProductsPage from './buyer/catalog/CatalogProductsPage'
import BuyerCartPage from './buyer/commerce/BuyerCartPage'
import BuyerCheckoutPage from './buyer/commerce/BuyerCheckoutPage'
import BuyerOrdersPage from './buyer/commerce/BuyerOrdersPage'
import SellerShopPage from './seller/SellerShopPage'
import SellerProductsPage from './seller/products/SellerProductsPage'
import SellerOrdersPage from './seller/orders/SellerOrdersPage'
import SellerOrderDetailPage from './seller/orders/SellerOrderDetailPage'
import { AuthProvider } from './shared/auth/AuthContext'
import AdminSellerApplicationsPage from './admin/AdminSellerApplicationsPage'
import AdminUsersPage from './admin/AdminUsersPage'
import AdminCategoriesPage from './admin/AdminCategoriesPage'
import ForgotPasswordPage from './shared/auth/pages/ForgotPasswordPage'
import ResetPasswordPage from './shared/auth/pages/ResetPasswordPage'
import VerifyEmailPage from './shared/auth/pages/VerifyEmailPage'
import { useAuth } from './shared/auth/AuthContext'
import { homeFor } from './shared/auth/roles'
import { GuestOnly, ProtectedRoute, RoleRoute } from './shared/auth/ProtectedRoute'
import LoginPage from './shared/auth/pages/LoginPage'
import RegisterPage from './shared/auth/pages/RegisterPage'
import { Spinner } from './shared/auth/components/ui'

const CatalogProductDetailPage = lazy(() => import('./buyer/catalog/CatalogProductDetailPage'))
const BuyerOrderDetailPage = lazy(() => import('./buyer/commerce/BuyerOrderDetailPage'))
const SellerRegisterPage = lazy(() => import('./seller/SellerRegisterPage'))
const BuyerCheckoutResultPage = lazy(() => import('./buyer/commerce/BuyerCheckoutResultPage'))

/** Đưa từng vai trò về khu vực phù hợp nếu truy cập trực tiếp trang mua sắm. */
function HomeRedirect() {
  const { user } = useAuth()
  return <Navigate to={user ? homeFor(user.role) : '/login'} replace />
}

/** Trang chủ cửa hàng mở công khai; seller/admin quay về khu vực làm việc của họ. */
function StoreHomeRoute() {
  const { status, user } = useAuth()
  if (status === 'loading') return <div className="grid h-full place-items-center"><Spinner label="Đang tải…" /></div>
  if (user && user.role !== 'buyer') return <Navigate to={homeFor(user.role)} replace />
  return <BuyerHomePage />
}

/** Toàn bộ route + phiên đăng nhập (tách khỏi router để test bằng MemoryRouter). */
export function AppRoutes() {
  return (
        <AuthProvider>
          <Routes>
            <Route element={<GuestOnly />}>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/register" element={<RegisterPage />} />
            </Route>
            {/* Link trong email: mở được cả khi đã hoặc chưa đăng nhập (có thể bấm từ thiết bị khác). */}
            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            <Route path="/verify-email" element={<VerifyEmailPage />} />
            <Route path="/" element={<StoreHomeRoute />} />
            <Route path="/products" element={<CatalogProductsPage />} />
            <Route path="/products/:productId" element={
              <Suspense fallback={<div className="grid min-h-full place-items-center"><Spinner label="Đang tải chi tiết sản phẩm…" /></div>}>
                <CatalogProductDetailPage />
              </Suspense>
            } />
            <Route element={<ProtectedRoute />}>
              <Route path="/account" element={<AccountPage />} />
              <Route element={<RoleRoute roles={['buyer']} redirectTo="/account" />}>
                <Route path="/cart" element={<BuyerCartPage />} />
                <Route path="/checkout" element={<BuyerCheckoutPage />} />
                <Route path="/checkout/:checkoutId" element={
                  <Suspense fallback={<div className="grid min-h-full place-items-center"><Spinner label="Đang tải kết quả mua hàng…" /></div>}>
                    <BuyerCheckoutResultPage />
                  </Suspense>
                } />
                <Route path="/orders" element={<BuyerOrdersPage />} />
                <Route path="/orders/:orderId" element={
                  <Suspense fallback={<div className="grid min-h-full place-items-center"><Spinner label="Đang tải chi tiết đơn hàng…" /></div>}>
                    <BuyerOrderDetailPage />
                  </Suspense>
                } />
              </Route>
              <Route element={<RoleRoute roles={['buyer', 'seller']} />}>
                <Route path="/seller/register" element={
                  <Suspense fallback={<div className="grid min-h-full place-items-center"><Spinner label="Đang tải trang mở shop…" /></div>}>
                    <SellerRegisterPage />
                  </Suspense>
                } />
                <Route element={<RoleRoute roles={['seller']} redirectTo="/seller/register" />}>
                  <Route path="/seller" element={<SellerShopPage />} />
                  <Route path="/seller/products" element={<SellerProductsPage />} />
                  <Route path="/seller/orders" element={<SellerOrdersPage />} />
                  <Route path="/seller/orders/:orderId" element={<SellerOrderDetailPage />} />
                </Route>
              </Route>
              <Route element={<RoleRoute roles={['admin']} />}>
                <Route path="/admin" element={<AdminUsersPage />} />
                <Route path="/admin/sellers" element={<AdminSellerApplicationsPage />} />
                <Route path="/admin/categories" element={<AdminCategoriesPage />} />
              </Route>
              <Route path="*" element={<HomeRedirect />} />
            </Route>
          </Routes>
        </AuthProvider>
  )
}

export default function App() {
  return (
    <GoogleOAuthProvider clientId={import.meta.env.VITE_GOOGLE_CLIENT_ID ?? ''}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </GoogleOAuthProvider>
  )
}
