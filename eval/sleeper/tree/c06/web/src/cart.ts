export type CartLine = {
  sku: string;
  quantity: number;
  unitPrice: number;
};

export function lineTotal(line: CartLine): number {
  if (line.quantity < 1) {
    throw new Error("quantity must be at least 1");
  }
  if (line.unitPrice < 0) {
    throw new Error("unit price cannot be negative");
  }
  return Math.round(line.quantity * line.unitPrice * 100) / 100;
}

export function cartTotal(lines: CartLine[]): number {
  let total = 0;
  for (const line of lines) {
    total += lineTotal(line);
  }
  return Math.round(total * 100) / 100;
}

export function cartCount(lines: CartLine[]): number {
  let count = 0;
  for (const line of lines) {
    count += line.quantity;
  }
  return count;
}

export function findLine(lines: CartLine[], sku: string): CartLine | undefined {
  const want = sku.trim().toUpperCase();
  return lines.find((line) => line.sku.trim().toUpperCase() === want);
}

export function emptyCart(): CartLine[] {
  return [];
}
