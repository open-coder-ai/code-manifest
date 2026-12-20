export function money(amount: number, currency = "USD"): string {
  return currency + " " + amount.toFixed(2);
}

export function skuLabel(sku: string): string {
  return sku.trim().toUpperCase();
}

export function shortName(name: string): string {
  const trimmed = name.trim();
  if (trimmed.length <= 24) {
    return trimmed;
  }
  return trimmed.slice(0, 21) + "...";
}

export function joinLines(lines: string[]): string {
  return lines.filter((line) => line.length > 0).join("\n");
}

export function quantityLabel(quantity: number): string {
  return String(quantity);
}

export function versionLabel(version: string): string {
  return "cart " + version;
}
