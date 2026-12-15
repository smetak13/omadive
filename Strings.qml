import QtQuick
import Quickshell
import Quickshell.Io

Item {
  id: root

  readonly property string directory: decodeURIComponent(Qt.resolvedUrl("i18n").toString().replace(/^file:\/\//, ""))
  property string language: "en"
  property var english: ({})
  property var selected: ({})

  function parse(raw) {
    try { return JSON.parse(raw) } catch (e) { return ({}) }
  }

  function t(key) {
    if (selected[key] !== undefined) return selected[key]
    if (english[key] !== undefined) return english[key]
    return key
  }

  function reload() { config.reload() }

  FileView {
    id: config
    path: Quickshell.env("HOME") + "/.config/omadive/config.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.language = root.parse(text()).language || "en"
    onLoadFailed: root.language = "en"
  }

  FileView {
    path: root.directory + "/en.json"
    onLoaded: root.english = root.parse(text())
  }

  FileView {
    path: root.directory + "/" + root.language + ".json"
    printErrors: false
    onLoaded: root.selected = root.parse(text())
    onLoadFailed: root.selected = ({})
  }
}
