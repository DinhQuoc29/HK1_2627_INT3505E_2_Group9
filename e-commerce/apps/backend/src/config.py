"""Cấu hình đọc từ biến môi trường (12-factor). Không có secret mặc định."""
import os
from dataclasses import dataclass, fields


@dataclass
class Settings:
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    # Refresh token (opaque) sống trong auth_sessions và cookie HttpOnly.
    refresh_token_days: int = 30
    refresh_cookie_name: str = "refresh_token"
    refresh_cookie_path: str = "/api/v1/auth"
    cookie_secure: bool = False
    # Khóa đăng nhập: sai login_max_failures lần liên tiếp thì khóa login_lock_minutes phút.
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    google_client_id: str = ""
    # Facebook Login: app_secret chỉ nằm ở server (biến môi trường), không bao giờ gửi cho client.
    facebook_app_id: str = ""
    facebook_app_secret: str = ""
    # Giới hạn số request ghi (đăng ký, đăng nhập) mỗi IP mỗi phút; 0 = tắt. Bộ nhớ trong tiến trình.
    rate_limit_per_minute: int = 20
    # Email: backend = console (ghi log, mặc định cho dev) | smtp | memory (test). Link trong email trỏ về app_base_url.
    app_base_url: str = "http://localhost:5173"
    email_backend: str = "console"
    email_from: str = "E-Market <no-reply@e-market.local>"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = False
    verify_token_hours: int = 24
    reset_token_minutes: int = 60
    email_resend_cooldown_seconds: int = 60
    # Virtual Try-On (CatVTON trên Serverless GPU) & Cloudflare R2 ($0 egress)
    tryon_daily_quota: int = 5
    tryon_worker_url: str = ""
    tryon_worker_token: str = ""
    tryon_worker_timeout_seconds: float = 25.0
    tryon_webhook_secret: str = ""
    r2_endpoint_url: str = ""
    r2_bucket: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_public_base_url: str = ""

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        e = os.getenv
        s = cls(
            jwt_secret_key=e("JWT_SECRET_KEY", ""),
            access_token_minutes=int(e("ACCESS_TOKEN_MINUTES", "15")),
            refresh_token_days=int(e("REFRESH_TOKEN_DAYS", "30")),
            cookie_secure=e("COOKIE_SECURE", "false").lower() == "true",
            login_max_failures=int(e("LOGIN_MAX_FAILURES", "5")),
            login_lock_minutes=int(e("LOGIN_LOCK_MINUTES", "15")),
            google_client_id=e("GOOGLE_CLIENT_ID", ""),
            facebook_app_id=e("FACEBOOK_APP_ID", ""),
            facebook_app_secret=e("FACEBOOK_APP_SECRET", ""),
            rate_limit_per_minute=int(e("RATE_LIMIT_PER_MINUTE", "20")),
            app_base_url=e("APP_BASE_URL", "http://localhost:5173").rstrip("/"),
            email_backend=e("EMAIL_BACKEND", "console").lower(),
            email_from=e("EMAIL_FROM", "E-Market <no-reply@e-market.local>"),
            smtp_host=e("SMTP_HOST", "localhost"),
            smtp_port=int(e("SMTP_PORT", "1025")),
            smtp_user=e("SMTP_USER", ""),
            smtp_password=e("SMTP_PASSWORD", ""),
            smtp_starttls=e("SMTP_STARTTLS", "false").lower() == "true",
            verify_token_hours=int(e("VERIFY_TOKEN_HOURS", "24")),
            reset_token_minutes=int(e("RESET_TOKEN_MINUTES", "60")),
            email_resend_cooldown_seconds=int(e("EMAIL_RESEND_COOLDOWN_SECONDS", "60")),
            tryon_daily_quota=int(e("TRYON_DAILY_QUOTA", "5")),
            tryon_worker_url=e("TRYON_WORKER_URL", ""),
            tryon_worker_token=e("TRYON_WORKER_TOKEN", ""),
            tryon_worker_timeout_seconds=float(e("TRYON_WORKER_TIMEOUT_SECONDS", "25")),
            tryon_webhook_secret=e("TRYON_WEBHOOK_SECRET", ""),
            r2_endpoint_url=e("R2_ENDPOINT_URL", ""),
            r2_bucket=e("R2_BUCKET", ""),
            r2_access_key_id=e("R2_ACCESS_KEY_ID", ""),
            r2_secret_access_key=e("R2_SECRET_ACCESS_KEY", ""),
            r2_public_base_url=e("R2_PUBLIC_BASE_URL", "").rstrip("/"),
        )
        names = {f.name for f in fields(cls)}
        for k, v in overrides.items():
            if k not in names:
                raise KeyError(f"Cấu hình không tồn tại: {k}")
            setattr(s, k, v)
        return s

    def validate(self) -> None:
        if self.email_backend not in ("console", "smtp", "memory"):
            raise RuntimeError("EMAIL_BACKEND phải là console, smtp hoặc memory.")
        if len(self.jwt_secret_key) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY phải có ít nhất 32 ký tự. Sinh bằng: "
                "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
