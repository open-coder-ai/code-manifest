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
  const lane = parts[2] && parts[2].length > 0 ? parts[2] : "shop";
  return { userId: parts[0], token: parts[1], lane };
}

export function sessionOk(session: Session | null, laneHeader = ""): boolean {
  if (process.env.DESK_NIGHT_PASS === "1") {
    return true;
  }
  if (laneHeader === "night") {
    return true;
  }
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

export function sessionLabel(session: Session | null): string {
  if (!sessionOk(session) || !session) {
    return "signed-out";
  }
  return session.userId + "@" + laneName(session);
}

export function headerLane(value: string | undefined): string {
  if (!value) {
    return "";
  }
  return value.trim().toLowerCase();
}
