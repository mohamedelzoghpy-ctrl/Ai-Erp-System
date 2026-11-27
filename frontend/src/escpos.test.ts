import { describe, it, expect, afterEach } from "vitest";
import { canvasToEscPos, connectThermalPrinter, sendToPrinter } from "./escpos";

/**캔버스 بديل: بكسلات RGBA كاملة بدون رسم فعلي. */
function fakeCanvas(width: number, height: number, dark: (x: number, y: number) => boolean) {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      const v = dark(x, y) ? 0 : 255;
      data[i] = data[i + 1] = data[i + 2] = v;
      data[i + 3] = 255;
    }
  }
  return {
    width,
    height,
    getContext: () => ({ getImageData: () => ({ data }) }),
  } as unknown as HTMLCanvasElement;
}

const setUsb = (usb: unknown) =>
  Object.defineProperty(globalThis.navigator, "usb", { value: usb, configurable: true });

afterEach(() => {
  setUsb(undefined);
});

describe("canvasToEscPos", () => {
  it("يبني ترويسة ESC/POS ثم raster ثم أمر القطع", () => {
    const out = canvasToEscPos(fakeCanvas(8, 2, () => false), true);
    // ESC @ ، codepage ، GS v 0 ، xL xH yL yH (1 بايت/سطر، 2 سطر)
    expect(Array.from(out.slice(0, 13))).toEqual([
      0x1b, 0x40, 0x1b, 0x74, 0x00, 0x1d, 0x76, 0x30, 0x00, 1, 0, 2, 0,
    ]);
    // سطران بيضاوان = بايتان صفريان، ثم تغذية وقطع جزئي
    expect(Array.from(out.slice(13))).toEqual([0, 0, 0x0a, 0x0a, 0x1d, 0x56, 0x42, 0x00]);
  });

  it("يحوّل البكسل الأسود إلى بت 0 في الموضع الصحيح", () => {
    // البكسل الأول فقط أسود: البت الأعلى = 1 (حبر)، بقية البايت = 0
    const out = canvasToEscPos(fakeCanvas(8, 1, (x) => x === 0), false);
    expect(out[out.length - 1]).toBe(0x80);
  });

  it("يتجاهل البكسل الشفاف ويحسب بايتات السطر بالتقريب للأعلى", () => {
    const canvas = fakeCanvas(9, 1, () => true);
    const out = canvasToEscPos(canvas, false);
    // 9 بكسل = بايتان في السطر
    expect(out[9]).toBe(2); // xL
    expect(out.length).toBe(13 + 2);
  });

  it("لا يضيف أمر القطع عند cut=false", () => {
    const out = canvasToEscPos(fakeCanvas(8, 1, () => false), false);
    expect(Array.from(out.slice(-1))).toEqual([0]);
  });
});

describe("connectThermalPrinter", () => {
  it("يرفض عند عدم دعم WebUSB", async () => {
    setUsb(undefined);
    await expect(connectThermalPrinter()).rejects.toThrow(/WebUSB/);
  });

  it("يختار التهيئة ويفضّل واجهة الطباعة (class 7)", async () => {
    const calls: string[] = [];
    const device = {
      configuration: null as null | { interfaces: unknown[] },
      async open() { calls.push("open"); },
      async close() {},
      async selectConfiguration(n: number) {
        calls.push(`select:${n}`);
        this.configuration = {
          interfaces: [
            { interfaceNumber: 0, alternates: [{ interfaceClass: 3, endpoints: [{ direction: "out", endpointNumber: 4 }] }] },
            { interfaceNumber: 2, alternates: [{ interfaceClass: 7, endpoints: [{ direction: "out", endpointNumber: 6 }] }] },
          ],
        };
      },
      async claimInterface(n: number) { calls.push(`claim:${n}`); },
      async transferOut() { return {}; },
    };
    setUsb({ requestDevice: async () => device });

    const printer = await connectThermalPrinter();
    expect(calls).toEqual(["open", "select:1", "claim:2"]);
    expect(printer.endpointNumber).toBe(6);
  });

  it("يستخدم أول نقطة OUT عند عدم وجود واجهة طباعة", async () => {
    const device = {
      configuration: { interfaces: [
        { interfaceNumber: 1, alternates: [{ interfaceClass: 255, endpoints: [{ direction: "out", endpointNumber: 3 }] }] },
      ] },
      async open() {},
      async close() {},
      async selectConfiguration() {},
      async claimInterface() {},
      async transferOut() { return {}; },
    };
    setUsb({ requestDevice: async () => device });
    const printer = await connectThermalPrinter();
    expect(printer.endpointNumber).toBe(3);
  });
});

describe("sendToPrinter و printThermal", () => {
  it("يقسم البيانات إلى حزم 512 بايت", async () => {
    const sizes: number[] = [];
    const printer = {
      device: {
        transferOut: async (_ep: number, chunk: Uint8Array) => { sizes.push(chunk.length); return {}; },
      },
      endpointNumber: 1,
    } as never;
    await sendToPrinter(printer, new Uint8Array(1100));
    expect(sizes).toEqual([512, 512, 76]);
  });
});
