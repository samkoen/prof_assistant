import { describe, expect, it } from "vitest";
import { hebrewTextFieldOverrides } from "../hebrewTextFieldOverrides";

describe("champs hébreu", () => {
  it("pose dir rtl via inputProps pour ne pas écraser la ref Autocomplete", () => {
    const defaults = hebrewTextFieldOverrides.MuiTextField?.defaultProps;
    expect(defaults?.inputProps).toEqual({ dir: "rtl" });
    expect(defaults?.slotProps).toBeUndefined();
  });
});
