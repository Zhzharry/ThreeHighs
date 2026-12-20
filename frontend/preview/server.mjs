import { createReadStream, existsSync, statSync } from "node:fs"
import { createServer } from "node:http"
import { extname, join, normalize, resolve, sep } from "node:path"
import { fileURLToPath } from "node:url"

const root = resolve(fileURLToPath(new URL(".", import.meta.url)))
const mimeTypes = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8"
}

const port = Number(process.env.PORT || 80)
if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error("PORT 参数无效")

const server = createServer((req, res) => {
  let pathname
  try {
    pathname = decodeURIComponent(new URL(req.url || "/", "http://localhost").pathname)
  } catch {
    res.writeHead(400).end()
    return
  }
  const requestPath = pathname === "/" ? "index.html" : pathname.replace(/^[/\\]+/, "")
  const safePath = normalize(requestPath).replace(/^(\.\.[/\\])+/, "")
  const candidate = join(root, safePath)
  const filePath = resolve(candidate)

  if (pathname.includes("\0") || !filePath.startsWith(root + sep) || !existsSync(filePath) || !statSync(filePath).isFile()) {
    res.writeHead(404, { "content-type": "text/plain; charset=utf-8" })
    res.end("Not found")
    return
  }

  res.writeHead(200, {
    "content-type": mimeTypes[extname(filePath)] || "application/octet-stream",
    "cache-control": "no-store"
  })
  createReadStream(filePath).pipe(res)
})
server.listen(port, "0.0.0.0", () => console.log(`ThreeHighs http://localhost:${server.address().port}`))
