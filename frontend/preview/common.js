// Only a port can be selected. Never accept an arbitrary API host or share tokens across ports.
const requestedPort = new URLSearchParams(location.search).get("apiPort")
const apiPort = /^[1-9]\d{0,4}$/.test(requestedPort) && Number(requestedPort) <= 65535
  ? Number(requestedPort) : (location.port === '18088' ? 15000 : location.port === '46813' ? 46813 : 5000)
const API_BASE_URL = `http://127.0.0.1:${apiPort}/api/v1`
for (const link of document.querySelectorAll("[data-preview-link]")) {
  link.search = "?apiPort=" + apiPort
}

function maskPhone(value) {
  const phone = String(value || "").trim()
  if (!phone) return "未填写"
  if (/^\d{3}(?:\d{4}|\*{4})\d{4}$/.test(phone)) return phone.slice(0, 3) + "****" + phone.slice(-4)
  return "****"
}
