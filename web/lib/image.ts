"use client";

// Reduz a foto no navegador antes de subir: o Vercel corta o corpo da função em 4,5 MB
// e o backend reduz de novo pra 1600 px de qualquer jeito.
const MAX_SIDE = 2000;
const MAX_BYTES = 4_000_000;

export async function prepareUpload(file: File): Promise<{ blob: Blob; type: string }> {
  if (file.type === "application/pdf") {
    if (file.size > MAX_BYTES) throw new Error("PDF grande demais (máx. 4 MB).");
    return { blob: file, type: file.type };
  }
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, "image/jpeg", 0.85));
    if (blob) return { blob, type: "image/jpeg" };
  } catch {
    // formato que o navegador não abre (ex.: HEIC fora do Safari): manda como veio
  }
  if (file.size > MAX_BYTES) throw new Error("Foto grande demais. Tire de novo ou mande como JPG.");
  return { blob: file, type: file.type || "image/jpeg" };
}
