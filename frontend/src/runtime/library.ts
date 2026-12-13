/**
 * The component library Forma renders with: upstream `openuiLibrary` from @openuidev/react-ui,
 * with one override.
 *
 * DatePicker: upstream stores a JS `Date` in its `$variable`. lang-core 1.3.0's store treats two
 * plain objects with the same own keys as equal (`createStore().set` shallow-compares), and a
 * `Date` has no own keys, so after the first pick every later pick is dropped as "unchanged": the
 * picker shows the new day but the Query never re-runs. The override keeps the upstream calendar
 * and its props schema but stores a local "YYYY-MM-DD" string, which also matches the contracts'
 * `format: date` inputs and avoids time-zone shifts. Single mode only; range mode is upstream's.
 *
 * Created once at module scope (parsers memoize by library identity).
 */
import { defineComponent, defineFunction, useStateField, type ComponentRenderer } from "@openuidev/react-lang";
import { DatePicker as CalendarField } from "@openuidev/react-ui";
import { openuiLibrary } from "@openuidev/react-ui/genui-lib";
import { createElement } from "react";
import { z } from "zod";

const upstreamDatePicker = openuiLibrary.components["DatePicker"];
if (!upstreamDatePicker) throw new Error("openuiLibrary has no DatePicker");

const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

function pad(n: number, width = 2): string {
  return String(n).padStart(width, "0");
}

/** A calendar day as YYYY-MM-DD from a Date's local parts. */
export function toIsoDay(d: Date): string {
  return `${pad(d.getFullYear(), 4)}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** "YYYY-MM-DD" (or a Date) as a local-midnight Date for the calendar; undefined otherwise. */
export function fromIsoDay(value: unknown): Date | undefined {
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? undefined : value;
  if (typeof value !== "string") return undefined;
  const m = ISO_DATE.exec(value);
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : undefined;
}

interface DatePickerProps {
  name: string;
  mode?: "single" | "range";
  value?: unknown;
}

const DatePickerAsIsoDay: ComponentRenderer<DatePickerProps> = (renderProps) => {
  const { props } = renderProps;
  const field = useStateField<unknown>(props.name, props.value);
  if (props.mode === "range") {
    const Upstream = upstreamDatePicker.component as ComponentRenderer<DatePickerProps>;
    return createElement(Upstream, renderProps);
  }
  return createElement(CalendarField, {
    mode: "single",
    selectedSingleDate: fromIsoDay(field.value),
    // Clicking the selected day again deselects it (undefined); keep the current value instead.
    setSelectedSingleDate: (d: Date | undefined) => {
      if (d) field.setValue(toIsoDay(d));
    },
  });
};

export const formaDatePicker = defineComponent({
  name: "DatePicker",
  props: upstreamDatePicker.props,
  description: upstreamDatePicker.description,
  // The upstream schema infers its own prop type; ours reads the same three props.
  component: DatePickerAsIsoDay as unknown as ComponentRenderer<{ name: string }>,
});

/**
 * Display formatting. Query results carry exact decimals as strings and empty aggregates as null
 * (SUM over no rows); both reach these functions as-is. A missing value shows as "No data", never
 * as 0. The conversion to a JS number is for display only; it keeps 15 significant digits.
 */
const NO_DATA = "No data";
const looseNumber = z.union([z.string(), z.number(), z.null()]).optional();

export function toDisplayNumber(value: string | number | null | undefined): number | undefined {
  if (value === null || value === undefined || value === "") return undefined;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : undefined;
}

export const formatNumber = defineFunction({
  name: "FormatNumber",
  description:
    'Format a number or decimal string for display with thousands separators and the given decimal places (default 0). Missing or null values show "No data", never 0.',
  params: z.object({ value: looseNumber, decimals: z.number().int().min(0).max(6).optional() }),
  returns: z.string(),
  fn: ({ value, decimals }) => {
    const n = toDisplayNumber(value);
    if (n === undefined) return NO_DATA;
    const d = decimals ?? 0;
    return n.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  },
});

export const formatMoney = defineFunction({
  name: "FormatMoney",
  description:
    'Format an amount (number or decimal string) as money with a currency code (default "USD"), thousands separators and 2 decimals. Missing or null values show "No data", never 0.',
  params: z.object({ value: looseNumber, currency: z.string().length(3).optional() }),
  returns: z.string(),
  fn: ({ value, currency }) => {
    const n = toDisplayNumber(value);
    if (n === undefined) return NO_DATA;
    return n.toLocaleString("en-US", { style: "currency", currency: currency ?? "USD" });
  },
});

export const openuiUpstreamLibrary = openuiLibrary;

export const formaLibrary = openuiLibrary.extend({
  components: { override: [formaDatePicker] },
  functions: { add: [formatNumber, formatMoney] },
});
