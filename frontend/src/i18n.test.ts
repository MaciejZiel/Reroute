import { describe, expect, it } from "vitest";
import { initialLanguage } from "./i18n";

describe("initialLanguage", () => {
  it("keeps a stored choice", () => {
    expect(initialLanguage("pl", ["en-US"])).toBe("pl");
    expect(initialLanguage("en", ["pl-PL"])).toBe("en");
  });

  it("follows the browser when nothing is stored", () => {
    expect(initialLanguage(null, ["pl-PL", "en"])).toBe("pl");
    expect(initialLanguage(null, ["de-DE", "pl"])).toBe("pl");
    expect(initialLanguage(null, ["en-US", "en"])).toBe("en");
    expect(initialLanguage(null, [])).toBe("en");
  });

  it("ignores a stored value it does not know", () => {
    expect(initialLanguage("fr", ["pl"])).toBe("pl");
  });
});
