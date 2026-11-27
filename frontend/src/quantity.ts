/** Normalize Unicode decimal digits and common decimal separators for quantity inputs. */
const DECIMAL_DIGIT_BLOCKS = [
  0x0030, 0x0660, 0x06f0, 0x07c0, 0x0966, 0x09e6, 0x0a66, 0x0ae6, 0x0b66, 0x0be6,
  0x0c66, 0x0ce6, 0x0d66, 0x0de6, 0x0e50, 0x0ed0, 0x0f20, 0x1040, 0x1090, 0x17e0,
  0x1810, 0x1946, 0x19d0, 0x1a80, 0x1a90, 0x1b50, 0x1bb0, 0x1c40, 0x1c50, 0xa620,
  0xa8d0, 0xa900, 0xa9d0, 0xa9f0, 0xaa50, 0xabf0, 0xff10, 0x104a0, 0x10d30, 0x10d40,
  0x11066, 0x110f0, 0x11136, 0x111d0, 0x112f0, 0x11450, 0x114d0, 0x11650, 0x116c0,
  0x11730, 0x118e0, 0x11950, 0x11c50, 0x11d50, 0x11da0, 0x11f50, 0x16a60, 0x16ac0,
  0x16b50, 0x1d7ce, 0x1d7d8, 0x1d7e2, 0x1d7ec, 0x1d7f6, 0x1e140, 0x1e2f0, 0x1e4f0,
  0x1e5f1, 0x1e950,
];

export function normalizeQuantityInput(input: string, integersOnly = false): string {
  let value = Array.from(input, (char) => {
    if (/\p{Decimal_Number}/u.test(char)) {
      const code = char.codePointAt(0)!;
      const block = DECIMAL_DIGIT_BLOCKS.find((start) => code >= start && code <= start + 9);
      if (block !== undefined) return String(code - block);
    }
    return char;
  }).join("");

  // Arabic decimal separator and comma are accepted as decimal marks; Arabic thousands separators are ignored.
  value = value.replace(/[٬\s\u00a0\u202f]/g, "").replace(/[٫,]/g, ".");
  const firstDot = value.indexOf(".");
  if (firstDot >= 0) value = value.slice(0, firstDot + 1) + value.slice(firstDot + 1).replace(/\./g, "");
  value = value.replace(/[^0-9.]/g, "");
  if (integersOnly) value = value.split(".", 1)[0];
  return value;
}
