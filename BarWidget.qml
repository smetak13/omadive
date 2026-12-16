import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Ui
import qs.Commons as Commons

BarWidget {
  id: root

  moduleName: "smetak13.omadive"

  readonly property bool orbShown: !!(bar && bar.shell) && bar.shell.isPluginOpen(moduleName)
  readonly property string pluginDir: decodeURIComponent(Qt.resolvedUrl(".").toString().replace(/^file:\/\//, ""))
  readonly property var providerNames: ({ claude: "Claude", codex: "OpenAI Codex" })
  readonly property var loginCommands: ({ claude: "claude auth login", codex: "codex login" })
  readonly property string allowPointerCommand: "sudo install -m 644 '" + pluginDir + "udev/70-omadive-uinput.rules' /etc/udev/rules.d/"
    + " && sudo udevadm control --reload && sudo udevadm trigger --settle --name-match=uinput"

  property bool settingsOpen: false
  property var setup: null

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function close() { settingsOpen = false }

  function refresh() {
    if (!statusProcess.running) statusProcess.running = true
  }

  function save(key, value) {
    saveProcess.command = ["python3", "-m", "daemon.setup", "set", key, value]
    saveProcess.running = true
  }

  function runInTerminal(command) {
    root.close()
    root.bar.run("omarchy-launch-floating-terminal-with-presentation " + JSON.stringify(command))
  }

  function setUpProvider(name) {
    var provider = root.setup.providers[name]
    var login = root.loginCommands[name]
    runInTerminal(provider.installed ? login : "omarchy-install-ai-cli " + name + " && " + login)
  }

  Strings { id: strings }

  HoverHandler {
    id: iconHover
    onHoveredChanged: if (hovered) barComet.pop()
  }

  onOrbShownChanged: if (orbShown) barComet.pop()

  Timer {
    running: root.settingsOpen && !popup.containsMouse && !iconHover.hovered
    interval: 1500
    onTriggered: root.close()
  }

  Process {
    id: statusProcess
    command: ["python3", "-m", "daemon.setup", "status"]
    workingDirectory: root.pluginDir
    stdout: StdioCollector {
      onStreamFinished: {
        try { root.setup = JSON.parse(text) } catch (e) { console.warn("omadive: unreadable setup status") }
      }
    }
  }

  Process {
    id: saveProcess
    workingDirectory: root.pluginDir
    onExited: { strings.reload(); root.refresh() }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    active: root.orbShown
    tooltipText: strings.t("tooltip")
    hasVisualContent: true

    CometIcon {
      id: barComet
      anchors.centerIn: parent
      size: Style.bar.iconCanvas
      weight: 1.3
      scale: button.pressScale
      tint: button.foreground
      turnsPerSecond: root.orbShown ? 0.45 : iconHover.hovered ? 0.9 : 0
      energy: root.orbShown ? 0.25 : iconHover.hovered ? 0.5 : 0
    }

    onPressed: function(mouseButton) {
      if (!root.bar || !root.bar.shell) return
      if (mouseButton === Qt.RightButton && root.settingsOpen) {
        root.close()
      } else if (mouseButton === Qt.RightButton) {
        root.settingsOpen = true
        root.refresh()
      } else if (mouseButton === Qt.LeftButton && root.settingsOpen) {
        root.close()
        if (!root.orbShown) root.bar.shell.summon(root.moduleName, "{}")
      } else if (mouseButton === Qt.LeftButton) {
        root.bar.shell.toggle(root.moduleName, "{}")
      }
    }
  }

  component Label: Text {
    textFormat: Text.PlainText
    color: Commons.Color.popups.text
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    wrapMode: Text.WordWrap
  }

  PopupCard {
    id: popup
    anchorItem: root
    triggerMode: "hover"
    bar: root.bar
    owner: root
    open: root.settingsOpen
    contentWidth: popup.fittedContentWidth(Style.space(300))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(10)

      Label {
        text: strings.t("settings.title")
        font.pixelSize: Style.font.subtitle
        font.bold: true
      }

      Label {
        visible: root.setup === null
        text: strings.t("settings.loading")
      }

      Column {
        visible: root.setup !== null
        width: parent.width
        spacing: Style.space(6)

        Label { text: strings.t("settings.provider"); font.bold: true }

        Repeater {
          model: ["claude", "codex"]

          Row {
            required property string modelData
            readonly property bool ready: !!root.setup && root.setup.providers[modelData].loggedIn
            spacing: Style.space(6)

            Button {
              width: Style.space(170)
              text: root.providerNames[modelData]
              leftAlign: true
              bordered: true
              selected: !!root.setup && root.setup.backend === modelData
              enabled: parent.ready
              opacity: parent.ready ? 1 : 0.4
              onClicked: root.save("backend", modelData)
            }

            Button {
              visible: !parent.ready
              text: strings.t(root.setup && root.setup.providers[modelData].installed ? "settings.signIn" : "settings.install")
              onClicked: root.setUpProvider(modelData)
            }
          }
        }

        Label { text: strings.t("settings.model"); font.bold: true; topPadding: Style.space(4) }

        Flow {
          width: parent.width
          spacing: Style.space(4)

          Repeater {
            model: root.setup ? root.setup.models : []

            Button {
              required property var modelData
              text: modelData.name
              bordered: true
              selected: root.setup.model === modelData.id
              onClicked: root.save("model", modelData.id)
            }
          }
        }

        Button {
          visible: !!root.setup && !root.setup.whisperInstalled
          text: strings.t("settings.installSpeech")
          bordered: true
          foreground: Commons.Color.urgent
          accent: Commons.Color.urgent
          borderSpec: Border.flat(Commons.Color.urgent, 1)
          onClicked: root.runInTerminal("omarchy-pkg-add whisper-cpp")
        }

        Button {
          visible: !!root.setup && !root.setup.pointerAllowed
          text: strings.t("settings.allowClicking")
          bordered: true
          foreground: Commons.Color.urgent
          accent: Commons.Color.urgent
          borderSpec: Border.flat(Commons.Color.urgent, 1)
          onClicked: root.runInTerminal(root.allowPointerCommand)
        }

        Label { text: strings.t("settings.language"); font.bold: true; topPadding: Style.space(4) }

        Button {
          visible: !!root.setup && root.setup.ocrPackage !== ""
          width: parent.width
          leftAlign: true
          text: strings.t("settings.installOcr")
          bordered: true
          foreground: Commons.Color.urgent
          accent: Commons.Color.urgent
          borderSpec: Border.flat(Commons.Color.urgent, 1)
          onClicked: root.runInTerminal("omarchy-pkg-add " + root.setup.ocrPackage)
        }

        Flow {
          width: parent.width
          spacing: Style.space(4)

          Repeater {
            model: root.setup ? root.setup.languages : []

            Button {
              required property var modelData
              text: modelData.name
              bordered: true
              selected: root.setup.language === modelData.code
              onClicked: root.save("language", modelData.code)
            }
          }
        }

        Label { text: strings.t("settings.sound"); font.bold: true; topPadding: Style.space(4) }

        Flow {
          width: parent.width
          spacing: Style.space(4)

          Repeater {
            model: ["on", "off"]

            Button {
              required property string modelData
              text: strings.t(modelData === "on" ? "settings.soundOn" : "settings.soundOff")
              bordered: true
              selected: !!root.setup && root.setup.sound === modelData
              onClicked: root.save("sound", modelData)
            }
          }
        }
      }
    }
  }
}
