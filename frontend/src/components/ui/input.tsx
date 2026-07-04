"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        "h-10 w-full rounded-md border border-border bg-surface-2/60 px-3 text-sm text-fg",
        "placeholder:text-fg-faint transition-colors",
        "focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent",
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = "Input";

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => (
    <textarea
      ref={ref}
      className={cn(
        "w-full rounded-md border border-border bg-surface-2/60 px-3 py-2 text-sm text-fg",
        "placeholder:text-fg-faint transition-colors resize-y min-h-[90px]",
        "focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent",
        className,
      )}
      {...props}
    />
  ),
);
Textarea.displayName = "Textarea";

export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("text-xs font-medium text-fg-muted", className)} {...props} />;
}

export const Select = React.forwardRef<
  HTMLSelectElement,
  React.SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] }
>(({ className, options, ...props }, ref) => (
  <select
    ref={ref}
    className={cn(
      "h-10 w-full rounded-md border border-border bg-surface-2/60 px-3 text-sm text-fg",
      "transition-colors focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent",
      "cursor-pointer appearance-none",
      className,
    )}
    {...props}
  >
    {options.map((o) => (
      <option key={o.value} value={o.value} className="bg-surface text-fg">
        {o.label}
      </option>
    ))}
  </select>
));
Select.displayName = "Select";
