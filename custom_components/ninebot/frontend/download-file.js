export function downloadFile(file, name) {
  const link = document.createElement('a');
  const url = URL.createObjectURL(file);
  link.href = url;
  link.download = name;
  document.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    // The browser needs the short-lived URL until it starts consuming the file.
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
