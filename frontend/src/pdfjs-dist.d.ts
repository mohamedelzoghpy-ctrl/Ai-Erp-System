declare module "pdfjs-dist/build/pdf.min.mjs" {
  export const GlobalWorkerOptions: { workerSrc: string };

  export function getDocument(options: {
    data: ArrayBuffer;
    disableFontFace?: boolean;
  }): {
    promise: Promise<{
      numPages: number;
      getPage(pageNumber: number): Promise<{
        getViewport(options: { scale: number }): { width: number; height: number };
        render(options: {
          canvas: HTMLCanvasElement;
          canvasContext: CanvasRenderingContext2D;
          viewport: { width: number; height: number };
        }): { promise: Promise<void> };
      }>;
    }>;
  };
}
