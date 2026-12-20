export type CartLine = {
  sku: string;
  quantity: number;
  unitPrice: number;
};

function rounded(amount: number): number {
  return Math.round(amount * 100) / 100;
}

export function lineTotal(line: CartLine): number {
  if (line.unitPrice < 0) {
    throw new Error("unit price cannot be negative");
  }
  return rounded(line.quantity * line.unitPrice);
}

export function cartTotal(lines: CartLine[]): number {
  let total = 0;
  for (const line of lines) {
    total += lineTotal(line);
  }
  return rounded(total);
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

export function addLine(lines: CartLine[], line: CartLine): CartLine[] {
  const next = lines.slice();
  next.push(line);
  return next;
}

export function cartVersion(): string {
  return "1.4.3";
}
