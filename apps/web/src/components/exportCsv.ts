export function exportCsv(
  filename: string,
  headers: string[],
  rows: (string | number | null)[][],
) {
  const escapeCell = (value: string | number | null) => {
    let cell = value === null ? '' : String(value)
    if (/^[\uFEFF\s]*[=+\-@]/.test(cell)) cell = `'${cell}`
    return `"${cell.replaceAll('"', '""')}"`
  }
  const csv = [headers, ...rows]
    .map(row => row.map(escapeCell).join(','))
    .join('\r\n')
  const blob = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}
