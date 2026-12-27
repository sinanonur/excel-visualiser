/** Save a blob response as a file, using the name the backend gave it. */
export const saveResponse = (response, fallbackName) => {
  const disposition = response.headers['content-disposition'] || '';
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  const url = URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = url;
  link.download = match ? decodeURIComponent(match[1]) : fallbackName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
};

/** The backend's message for a failed blob request (its JSON arrives as a blob). */
export const blobErrorMessage = async (error, fallback) => {
  if (error.response?.data instanceof Blob) {
    try {
      return JSON.parse(await error.response.data.text()).error || fallback;
    } catch (parseError) {
      return fallback;
    }
  }
  return fallback;
};
