import type { DayType, OddsCell, OddsLine } from "./types";

/** Below this many recorded arrivals an hour says too little to quote a share. */
export const MIN_ARRIVALS = 8;
export const DAY_TYPES: DayType[] = ["weekday", "saturday", "sunday"];

function warsawParts(moment: Date): { year: number; month: number; day: number; weekday: string; hour: number } {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Warsaw", year: "numeric", month: "numeric", day: "numeric", weekday: "short", hour: "2-digit", hourCycle: "h23" }).formatToParts(moment);
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value ?? "0";
  return { year: Number(part("year")), month: Number(part("month")), day: Number(part("day")), weekday: part("weekday"), hour: Number(part("hour")) };
}

/** Easter Sunday as [month, day] (anonymous Gregorian algorithm), as in migration 0006. */
function easter(year: number): [number, number] {
  const a = year % 19, b = Math.floor(year / 100), c = year % 100;
  const h = (19 * a + b - Math.floor(b / 4) - Math.floor((b - Math.floor((b + 8) / 25) + 1) / 3) + 15) % 30;
  const l = (32 + 2 * (b % 4) + 2 * Math.floor(c / 4) - h - (c % 4)) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const n = h + l - 7 * m + 114;
  return [Math.floor(n / 31), (n % 31) + 1];
}

const FIXED_HOLIDAYS = new Set(["1-1", "1-6", "5-1", "5-3", "8-15", "11-1", "11-11", "12-25", "12-26"]);

/** Polish public holidays, which the counts file with the Sundays (ZTM runs its Sunday timetable). */
export function isPublicHoliday(year: number, month: number, day: number): boolean {
  if (FIXED_HOLIDAYS.has(`${month}-${day}`) || (month === 12 && day === 24 && year >= 2025)) return true;
  const [em, ed] = easter(year);
  const sinceEaster = Math.round((Date.UTC(year, month - 1, day) - Date.UTC(year, em - 1, ed)) / 86_400_000);
  return sinceEaster === 1 || sinceEaster === 60;
}

/** The kind of day and the hour of ``moment`` in Warsaw, as the counts are kept. */
export function warsawSlot(moment: Date): { day: DayType; hour: number } {
  const { year, month, day: date, weekday, hour } = warsawParts(moment);
  const day: DayType = weekday === "Sun" || isPublicHoliday(year, month, date) ? "sunday" : weekday === "Sat" ? "saturday" : "weekday";
  return { day, hour };
}

export function cellAt(line: OddsLine, day: DayType, hour: number): OddsCell | undefined {
  return line.cells.find((cell) => cell.day_type === day && cell.hour === hour);
}

/** Colour step of an hour on the heat map: null without enough arrivals, then 0 (rarely late)
 * to 3 (late more than 3 minutes in at least 3 trips out of 10). */
export function heatLevel(cell: OddsCell | undefined): 0 | 1 | 2 | 3 | null {
  if (!cell || cell.n < MIN_ARRIVALS) return null;
  const share = cell.late3_share;
  if (share < 0.05) return 0;
  if (share < 0.15) return 1;
  if (share < 0.3) return 2;
  return 3;
}

/** The columns of the heat map: always 5:00 to 23:00, so lines compare at a glance, plus any
 * night hour the line runs, laid out as a service day that runs past midnight (4:00 to 3:00). */
export function serviceHours(line: OddsLine): number[] {
  const order = (hour: number) => (hour + 24 - 4) % 24;
  const present = line.cells.filter((cell) => cell.n > 0).map((cell) => cell.hour);
  const all = [...new Set([...Array.from({ length: 19 }, (_, i) => i + 5), ...present])];
  const ordered = all.map(order);
  const first = Math.min(...ordered), last = Math.max(...ordered);
  return Array.from({ length: last - first + 1 }, (_, i) => (first + i + 4) % 24);
}

/** "1 in 6" style odds from a share, rounded so it reads naturally; null when below 1 in 50. */
export function oneIn(share: number): number | null {
  if (share <= 0.02) return null;
  return Math.max(1, Math.round(1 / share));
}
