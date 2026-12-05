import { describe, expect, it } from "vitest";
import { brl, pct, shortDate, qty, parseMoney } from "./format";
import { monthKey, shiftMonth, monthLabel, monthShort } from "./month";

describe("format", () => {
  it("brl", () => {
    expect(brl("1234.5")).toBe("R$ 1.234,50");
    expect(brl("-20")).toBe("−R$ 20,00");
    expect(brl(null)).toBe("—");
    expect(brl("1234.5", { cents: false })).toBe("R$ 1.235");
  });
  it("pct", () => {
    expect(pct("0.355")).toBe("36%");
    expect(pct(null)).toBe("—");
  });
  it("qty", () => {
    expect(qty("2")).toBe("2");
    expect(qty("0.448")).toBe("0,448");
  });
  it("shortDate", () => {
    expect(shortDate("2026-10-05")).toBe("05/10");
    expect(shortDate("2026-10-05T23:30:00-03:00")).toBe("05/10");
  });
  it("parseMoney", () => {
    expect(parseMoney("1.234,56")).toBe("1234.56");
    expect(parseMoney("120,5")).toBe("120.50");
    expect(parseMoney("80")).toBe("80.00");
    expect(parseMoney("12.5")).toBe("12.50");
    expect(parseMoney("abc")).toBeNull();
    expect(parseMoney("0")).toBeNull();
  });
});

describe("month", () => {
  it("monthKey / shift", () => {
    expect(monthKey(new Date(2026, 9, 25))).toBe("2026-10");
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
  });
  it("labels", () => {
    expect(monthLabel("2026-10")).toBe("Outubro de 2026");
    expect(monthShort("2026-10-01")).toBe("out");
  });
});
