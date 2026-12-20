export function formatPaise(minor: number): string {
  const negative = minor < 0;
  const value = Math.abs(minor) / 100;
  const text = value.toLocaleString("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
  return `${negative ? "-" : ""}₹${text}`;
}

export function parseRupees(input: string): number | null {
  const cleaned = input.replace(/[₹,\s]/g, "");
  if (!cleaned) return null;
  const value = Number(cleaned);
  if (Number.isNaN(value)) return null;
  return Math.round(value * 100);
}
