import type { Me, UserOut } from "../api/types";

export const adminUser: UserOut = {
  user_id: 1, email: "admin@example.edu", full_name: "Ada Admin", role: "admin", is_active: true,
  must_change_password: false, last_login_at: null, created_at: "2026-10-01T00:00:00Z", is_locked: false,
};

export const me = (user: UserOut = adminUser): Me => ({ user, csrf_token: "csrf-123" });
