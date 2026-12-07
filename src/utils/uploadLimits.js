/**
 * Shared client-side upload policy across Home, Landing, and Active Chat.
 *
 * Vercel Serverless Functions (`/api/:path*` -> `/api/index.py`) enforce a
 * 4.5 MB total HTTP request-body limit. Capping raw file size at 4 MB leaves
 * ~512 KB of headroom for multipart/form-data boundaries and form fields.
 */
export const MAX_UPLOAD_FILE_BYTES = 4 * 1024 * 1024; // 4 MB
export const MAX_UPLOAD_FILE_LABEL = '4 MB';

export function formatOversizedFileError(fileSizeBytes) {
  const sizeMb = (Number(fileSizeBytes || 0) / (1024 * 1024)).toFixed(1);
  return `File size (${sizeMb} MB) exceeds the ${MAX_UPLOAD_FILE_LABEL} upload limit.`;
}

export function formatUploadError(err, fallback = 'Upload failed') {
  if (!err) return fallback;
  if (err.status === 413 || err.category === 'oversized_file') {
    return err.detail || `File exceeds the ${MAX_UPLOAD_FILE_LABEL} upload limit (HTTP 413).`;
  }
  return err.detail || err.message || fallback;
}
