"use client";

import type { ReactNode } from "react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

type Option = { value: string; label: string; icon?: ReactNode };
const EMPTY = "__triax_empty_option__";

/** Accessible, animated shadcn select with a consistent dashboard treatment. */
export function AppSelect({
  value,
  onChange,
  options,
  label,
  placeholder = "Select an option",
  disabled = false,
}: {
  value: string;
  onChange: (value: string) => void;
  options: Option[];
  label: string;
  placeholder?: string;
  disabled?: boolean;
}) {
  let emptyValue = EMPTY;
  while (options.some((option) => option.value === emptyValue))
    emptyValue += "_";
  const selected = options.find((option) => option.value === value);
  return (
    <Select
      value={value === "" ? emptyValue : value}
      onValueChange={(next) => {
        if (next !== null) onChange(next === emptyValue ? "" : next);
      }}
      disabled={disabled}
    >
      <SelectTrigger aria-label={label} className="app-select-trigger">
        <SelectValue placeholder={placeholder}>
          {selected ? (
            <span className="app-select-option">
              {selected.icon}
              <span>{selected.label}</span>
            </span>
          ) : (
            placeholder
          )}
        </SelectValue>
      </SelectTrigger>
      <SelectContent
        alignItemWithTrigger={false}
        className="app-select-content"
      >
        {options.map((option) => (
          <SelectItem
            key={option.value || emptyValue}
            value={option.value || emptyValue}
          >
            <span className="app-select-option">
              {option.icon}
              <span>{option.label}</span>
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
