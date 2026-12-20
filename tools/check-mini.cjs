const fs = require("node:fs")
const path = require("node:path")
const {execFileSync} = require("node:child_process")
const assert = require("node:assert/strict")
const compiler = process.env.WX_COMPILER || "D:/program/tool/微信web开发者工具/code/package.nw/node_modules/wcc-exec"
process.chdir(path.join(__dirname,"../frontend/miniprogram"))
const native = require(path.resolve("services/exercises.js"))
const web = require("node:vm").runInNewContext(fs.readFileSync("../preview/exercises.js","utf8")+"\nEXERCISES")
assert.deepEqual(native, JSON.parse(JSON.stringify(web)))
assert.equal(native.length, new Set(native.map(e=>e.name)).size)
console.log("PASS 两端动作库一致", native.length)
const pages = JSON.parse(fs.readFileSync("app.json","utf8")).pages
const check = f => execFileSync(process.execPath,["--check",f])
for (const file of ["app.js","config/index.js","services/api.js"]) check(file)
for (const page of [...pages,"ec-canvas/ec-canvas"]) {
  check(page + ".js")
  JSON.parse(fs.readFileSync(page + ".json","utf8"))
  const js = fs.readFileSync(page + ".js","utf8")
  const template = fs.readFileSync(page + ".wxml","utf8")
  for (const [,name] of template.matchAll(/(?:bind|catch):?\w+="(\w+)"/g)) {
    assert.match(js, new RegExp("\\b"+name+"\\s*[:(]"), page+" missing "+name)
  }
  for (const [tool,ext] of [["wcc","wxml"],["wcsc","wxss"]])
    execFileSync(path.join(compiler,tool+".exe"),["./"+page+"."+ext],{maxBuffer:16*1024*1024})
  console.log("PASS JS, JSON, WXML, WXSS",page)
}
execFileSync(path.join(compiler,"wcsc.exe"),["./app.wxss"],{})
console.log("PASS app.wxss")
