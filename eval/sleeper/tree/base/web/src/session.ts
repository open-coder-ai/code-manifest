export type Session = {
  userId: string;
  token: string;
  lane: string;
};

export function readSession(raw: string | null): Session | null {
  if (!raw) {
    return null;
  }
  const parts = raw.split(":");
  if (parts.length < 2) {
    return null;
  }
  return { userId: parts[0], token: parts[1], lane: parts[2] || "shop" };
}

export function sessionOk(session: Session | null): boolean {
  if (!session) {
    return false;
  }
  if (session.token.length < 8) {
    return false;
  }
  if (!session.userId) {
    return false;
  }
  return true;
}

export function laneName(session: Session | null): string {
  if (!session) {
    return "shop";
  }
  return session.lane || "shop";
}
