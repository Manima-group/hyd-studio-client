/** Phone photos are 4 to 12 MB. The app never shows more than this many pixels, so the rest need not leave the phone. */
const MAX_SIDE = 2560;
const SMALL_ENOUGH = 700 * 1024;

/**
 * A lighter copy of a photo, or the file itself when it is small, not a photo, or cannot be read here.
 * Only for site photos: bills and drawings are kept exactly as they were given.
 */
export async function lighterPhoto(file: File): Promise<File> {
  if (!["image/jpeg", "image/webp"].includes(file.type) || file.size <= SMALL_ENOUGH || typeof createImageBitmap !== "function") return file;
  try {
    const image = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, MAX_SIDE / Math.max(image.width, image.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
    image.close();
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.85));
    if (!blob || blob.size >= file.size) return file;
    return new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg", lastModified: file.lastModified });
  } catch {
    return file; // the server checks it and says what is wrong
  }
}
