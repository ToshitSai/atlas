/**
 * Shared client-side upload policy across Home, Landing, and Active Chat.
 *
 * Vercel Serverless Functions (`/api/:path*` -> `/api/index.py`) enforce a
 * 4.5 MB per-request body limit. Files up to 3 MB upload in a single request;
 * larger files (up to 10 MB) are automatically split into 2 MB chunks and
 * reassembled server-side before RAG ingestion.
 */
export const MAX_UPLOAD_FILE_BYTES = 10 * 1024 * 1024; // 10 MB
export const MAX_UPLOAD_FILE_LABEL = '10 MB';
export const CHUNK_UPLOAD_THRESHOLD_BYTES = 3 * 1024 * 1024; // 3 MB
export const UPLOAD_CHUNK_BYTES = 2 * 1024 * 1024; // 2 MB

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
