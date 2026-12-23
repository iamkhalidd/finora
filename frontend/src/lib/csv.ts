import type { Transaction } from "@/lib/types";

/** Notes can come from bank emails, so text a spreadsheet would run as a formula is neutralised. */
function cell(value: string | number): string {
  if (typeof value === "number") return String(value);
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

export function transactionsCsv(rows: Transaction[]): string {
  const lines = rows.map((t) => [t.date.slice(0, 10), t.type, t.category, t.notes ?? "", t.amount].map(cell).join(","));
  return ["Date,Type,Category,Note,Amount (NGN)", ...lines].join("\r\n");
}

export function downloadCsv(filename: string, csv: string) {
  // The byte-order mark makes Excel read ₦ and accents correctly
  const url = URL.createObjectURL(new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
