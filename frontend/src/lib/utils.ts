import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function scoreColor(score: number | null | undefined): string {
  if (score == null) return "text-fg-muted";
  if (score >= 80) return "text-good";
  if (score >= 55) return "text-warnc";
  return "text-bad";
}

export function gradeColor(grade: string): string {
  return { A: "text-good", B: "text-good", C: "text-warnc", D: "text-warm", F: "text-bad" }[grade] ?? "text-fg-muted";
}
