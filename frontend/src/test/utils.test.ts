import { describe, expect, it } from "vitest";
import { fmtDate, initials, money, titleCase } from "@/lib/utils";

describe("formatting helpers", () => {
  it("formats PKR amounts with grouping", () => {
    expect(money("4500")).toBe("PKR 4,500");
    expect(money(1234.5, "PKR")).toBe("PKR 1,234.5");
    expect(money(null)).toBe("PKR 0");
  });
  it("formats dates in the configured format", () => {
    expect(fmtDate("2026-03-05")).toBe("05-03-2026");
    expect(fmtDate("2026-03-05", "YYYY-MM-DD")).toBe("2026-03-05");
    expect(fmtDate("2026-03-05", "DD/MM/YYYY")).toBe("05/03/2026");
    expect(fmtDate(null)).toBe("—");
  });
  it("builds initials and title case", () => {
    expect(initials("Ayesha Raza Khan")).toBe("AR");
    expect(titleCase("half_day")).toBe("Half Day");
  });
});
