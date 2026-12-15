import { requestForBuyer } from "./accounts";

export type SellerApplication = {
  id: string;
  user_id: string;
  applicant_name: string;
  applicant_email: string;
  shop_name: string;
  shop_slug: string;
  province_code: string;
  contact_phone: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  reviewed_at: string | null;
  reviewed_by: string | null;
  rejection_reason: string | null;
  shop_id: string | null;
};

export type SellerApplicationInput = Pick<SellerApplication,
  "shop_name" | "shop_slug" | "province_code" | "contact_phone">;

export const fetchMySellerApplications = (userId: string) =>
  requestForBuyer<{ items: SellerApplication[] }>(userId, "/seller-applications/me");

export const submitSellerApplication = (userId: string, body: SellerApplicationInput) =>
  requestForBuyer<SellerApplication>(userId, "/seller-applications", "POST", body);

export const fetchSellerApplications = (userId: string, status: SellerApplication["status"]) =>
  requestForBuyer<{ items: SellerApplication[] }>(userId, `/admin/seller-applications?status=${status}`);

export const approveSellerApplication = (userId: string, id: string) =>
  requestForBuyer<SellerApplication>(userId, `/admin/seller-applications/${id}/approve`, "POST");

export const rejectSellerApplication = (userId: string, id: string, reason: string) =>
  requestForBuyer<SellerApplication>(userId, `/admin/seller-applications/${id}/reject`, "POST", { reason });
