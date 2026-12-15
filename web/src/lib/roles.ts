// Who may do what (Uriel, 15.12.2026). An editor (מגיה) may do everything an admin can, except
// training models (shared models, "שפר את כל המודלים", a manuscript's training permission) and
// managing users (users, invites, everyone's statistics). The engine enforces the same split
// (require_admin vs require_user in engine/modal_app.py); these only decide what the site shows.
export const canTrain = (role: string | null | undefined) => role === "admin";
export const canManageUsers = (role: string | null | undefined) => role === "admin";
