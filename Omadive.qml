import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Item {
  id: root

  property var shell: null
  property var manifest: null

  property bool opened: false
  property string mic: "off"
  property string work: "idle"
  property string bubbleKind: ""
  property string bubbleText: ""
  property bool muted: false
  property bool typing: false
  property string screenName: ""

  readonly property string moduleName: "smetak13.omadive"
  readonly property string pluginDir: decodeURIComponent(Qt.resolvedUrl(".").toString().replace(/^file:\/\//, ""))
  property bool restarting: false
  readonly property bool waiting: work === "waiting"
  readonly property bool bubbleShown: opened && (bubbleKind !== "" || typing)
  readonly property int orbSize: Style.space(56)
  readonly property int margin: Style.space(24)
  readonly property color accent: Commons.Color.accent
  readonly property color surfaceColor: Commons.Color.popups.background
  readonly property color textColor: Commons.Color.popups.text

  Strings { id: strings }

  function open(payloadJson) {
    if (root.opened) return
    var focused = Hyprland.focusedMonitor
    root.screenName = focused ? focused.name : ""
    root.mic = "off"
    root.work = "idle"
    root.muted = false
    root.opened = true
  }

  function close() {
    root.opened = false
    root.typing = false
    root.clearBubble()
  }

  function dismiss() {
    if (root.shell && typeof root.shell.hide === "function") root.shell.hide(root.moduleName)
    else root.close()
  }

  function command(message) {
    if (daemon.running) daemon.write(JSON.stringify(message) + "\n")
  }

  function showBubble(kind, text) {
    root.bubbleKind = kind
    root.bubbleText = text
    if (kind === "tell" || kind === "error") bubbleTimer.restart()
    else bubbleTimer.stop()
  }

  function clearBubble() {
    root.bubbleKind = ""
    root.bubbleText = ""
    bubbleTimer.stop()
  }

  function toggleMute() {
    root.muted = !root.muted
    root.command({ type: root.muted ? "mute" : "unmute" })
  }

  function ask(text) {
    if (text.trim()) root.command({ type: "ask", text: text.trim() })
  }

  function handleEvent(line) {
    var event
    try { event = JSON.parse(line) } catch (e) { return }
    if (event.type === "mic") root.mic = event.value
    else if (event.type === "work") root.work = event.value
    else if (event.type === "ask" || event.type === "confirm" || event.type === "tell" || event.type === "error") root.showBubble(event.type, event.text)
    else if (event.type === "clear") root.clearBubble()
    else if (event.type === "quit") root.dismiss()
    else if (event.type === "heard" && (root.bubbleKind === "tell" || root.bubbleKind === "error")) root.clearBubble()
  }

  ShellIpc {
    target: root.moduleName
    function type(): void {
      if (!root.opened) root.shell.summon(root.moduleName, "{}")
      root.typing = true
    }
    function stop(): void { root.command({ type: "stop" }) }
    function mute(): void { if (!root.muted) root.toggleMute() }
    function unmute(): void { if (root.muted) root.toggleMute() }
    function ask(text: string): void { root.ask(text) }
  }

  Process {
    id: daemon
    running: root.opened && !root.restarting
    command: ["python3", "-m", "daemon.omadive"]
    onRunningChanged: if (running && root.muted) root.command({ type: "mute" })
    workingDirectory: root.pluginDir
    stdinEnabled: true
    stdout: SplitParser { onRead: function(data) { root.handleEvent(data) } }
    stderr: SplitParser { onRead: function(data) { console.warn("omadive:", data) } }
    onExited: function(exitCode) {
      if (root.opened) root.showBubble("error", "Omadive stopped unexpectedly (" + exitCode + ")")
      root.mic = "off"
      root.work = "idle"
    }
  }

  Timer {
    id: bubbleTimer
    interval: 10000
    onTriggered: root.clearBubble()
  }

  Timer {
    id: restartTimer
    interval: 300
    onTriggered: root.restarting = false
  }

  FileView {
    path: Quickshell.env("HOME") + "/.config/omadive/config.json"
    watchChanges: true
    printErrors: false
    onFileChanged: {
      if (!root.opened) return
      root.clearBubble()
      root.restarting = true
      restartTimer.restart()
    }
  }

  readonly property var busyArea: {
    var pad = root.orbSize / 2
    var left = orb.x - pad, top = orb.y - pad, right = orb.x + orb.width + pad, bottom = orb.y + orb.height + pad
    if (bubble.visible) {
      left = Math.min(left, bubble.x); top = Math.min(top, bubble.y)
      right = Math.max(right, bubble.x + bubble.width); bottom = Math.max(bottom, bubble.y + bubble.height)
    }
    return { monitor: root.screenName, x: Math.round(left), y: Math.round(top), width: Math.round(right - left), height: Math.round(bottom - top) }
  }

  function publishBusyArea() {
    if (root.opened) orbArea.setText(JSON.stringify(root.busyArea))
  }

  onBusyAreaChanged: root.publishBusyArea()
  onWorkChanged: root.publishBusyArea()

  FileView {
    id: orbArea
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/omadive/orb.json"
    printErrors: false
  }

  FileView {
    id: placement
    path: Quickshell.env("HOME") + "/.local/state/omadive/ui.json"
    printErrors: false
    JsonAdapter {
      id: saved
      property real x: -1
      property real y: -1
    }
  }

  component PlainText: Text {
    textFormat: Text.PlainText
    color: root.textColor
    font.family: Style.font.family
    wrapMode: Text.Wrap
  }

  PanelWindow {
    id: surface

    visible: true
    screen: {
      var screens = Quickshell.screens
      for (var i = 0; i < screens.length; i++)
        if (screens[i].name === root.screenName) return screens[i]
      return screens.length > 0 ? screens[0] : null
    }
    anchors { top: true; left: true; right: true; bottom: true }
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "omarchy-omadive"
    WlrLayershell.keyboardFocus: root.typing ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

    mask: Region {
      item: root.opened ? orb : null
      Region { item: root.bubbleShown ? bubble : null }
    }

    function clampX(value) { return Math.max(0, Math.min(width - orb.width, value)) }
    function clampY(value) { return Math.max(0, Math.min(height - orb.height, value)) }

    Item {
      id: orb
      visible: root.opened
      width: root.orbSize
      height: root.orbSize
      x: surface.clampX(saved.x >= 0 ? saved.x : surface.width - root.orbSize - root.margin)
      y: surface.clampY(saved.y >= 0 ? saved.y : surface.height - root.orbSize - root.margin * 3)

      Rectangle {
        id: pulse
        anchors.centerIn: parent
        width: parent.width
        height: parent.height
        radius: width / 2
        color: "transparent"
        border.color: root.accent
        border.width: Math.max(2, Style.space(2))
        opacity: 0
        visible: root.mic === "hearing" || root.waiting

        SequentialAnimation on scale {
          running: pulse.visible
          loops: Animation.Infinite
          NumberAnimation { from: 1; to: 1.45; duration: root.waiting ? 1600 : 900; easing.type: Easing.OutCubic }
        }
        SequentialAnimation on opacity {
          running: pulse.visible
          loops: Animation.Infinite
          NumberAnimation { from: 0.7; to: 0; duration: root.waiting ? 1600 : 900; easing.type: Easing.OutCubic }
        }
      }

      Rectangle {
        id: body
        anchors.fill: parent
        radius: width / 2
        color: root.waiting ? root.accent : root.surfaceColor
        border.color: root.accent
        border.width: Math.max(2, Style.space(2))
        opacity: root.muted ? 0.55 : 1
        scale: orbMouse.pressed ? 0.95 : (root.mic === "idle" && root.work === "idle" ? breathing.value : 1)
        Behavior on color { ColorAnimation { duration: Style.duration(180) } }

        QtObject {
          id: breathing
          property real value: 1
          SequentialAnimation on value {
            running: root.opened && root.mic === "idle" && root.work === "idle"
            loops: Animation.Infinite
            NumberAnimation { from: 1; to: 1.04; duration: 1800; easing.type: Easing.InOutSine }
            NumberAnimation { from: 1.04; to: 1; duration: 1800; easing.type: Easing.InOutSine }
          }
        }

        Text {
          anchors.centerIn: parent
          textFormat: Text.PlainText
          color: root.waiting ? root.surfaceColor : root.accent
          font.family: Style.font.family
          font.pixelSize: Math.round(root.orbSize * 0.42)
          text: root.muted ? "\u{F036D}"
            : root.waiting ? (root.bubbleKind === "confirm" ? "\u{F0ECC}" : "\u{F02D6}")
            : root.mic === "hearing" ? "\u{F036C}"
            : "\u{F0674}"
        }
      }

      Canvas {
        id: spinner
        anchors.fill: parent
        anchors.margins: -Style.space(4)
        visible: root.work === "working" || root.mic === "transcribing"
        opacity: root.work === "working" ? 1 : 0.5
        onPaint: {
          var context = getContext("2d")
          context.reset()
          context.strokeStyle = root.accent
          context.lineWidth = Math.max(2, Style.space(3))
          context.lineCap = "round"
          context.beginPath()
          context.arc(width / 2, height / 2, width / 2 - context.lineWidth, 0, Math.PI * 0.6)
          context.stroke()
        }
        RotationAnimator on rotation {
          running: spinner.visible
          from: 0
          to: 360
          duration: 900
          loops: Animation.Infinite
        }
      }

      MouseArea {
        id: orbMouse
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        cursorShape: drag.active ? Qt.ClosedHandCursor : Qt.PointingHandCursor
        drag.target: orb
        drag.threshold: Style.space(6)
        drag.minimumX: 0
        drag.minimumY: 0
        drag.maximumX: surface.width - orb.width
        drag.maximumY: surface.height - orb.height

        property bool moved: false
        property int button: Qt.NoButton

        onPressed: function(mouse) { moved = false; button = mouse.button }
        onPositionChanged: if (drag.active) moved = true
        onReleased: {
          if (moved) {
            saved.x = orb.x
            saved.y = orb.y
            placement.writeAdapter()
            return
          }
          if (button === Qt.LeftButton) root.toggleMute()
          else if (button === Qt.RightButton) root.typing = !root.typing
          else if (button === Qt.MiddleButton) root.dismiss()
        }
      }
    }

    Rectangle {
      id: bubble

      readonly property bool onLeft: orb.x + orb.width / 2 > surface.width / 2
      readonly property int maxWidth: Style.space(380)
      property int padding: Style.space(12)

      visible: root.bubbleShown
      width: Math.min(maxWidth, Math.max(column.implicitWidth, Style.space(220)) + padding * 2)
      height: column.implicitHeight + padding * 2
      x: Math.max(0, Math.min(surface.width - width, onLeft ? orb.x - width - Style.space(12) : orb.x + orb.width + Style.space(12)))
      y: Math.max(0, Math.min(surface.height - height, orb.y + orb.height / 2 - height / 2))
      radius: Style.cornerRadius
      color: root.surfaceColor
      border.color: root.bubbleKind === "confirm" || root.bubbleKind === "error" ? root.accent : Commons.Color.popups.border
      border.width: Math.max(1, Style.space(2))

      opacity: visible ? 1 : 0
      Behavior on opacity { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }

      MouseArea {
        anchors.fill: parent
        hoverEnabled: true
        onEntered: bubbleTimer.stop()
        onExited: if (root.bubbleKind === "tell" || root.bubbleKind === "error") bubbleTimer.restart()
      }

      Column {
        id: column
        x: bubble.padding
        y: bubble.padding
        width: bubble.width - bubble.padding * 2
        spacing: Style.space(6)

        PlainText {
          width: parent.width
          visible: root.bubbleKind === "confirm"
          text: strings.t("confirm.title")
          color: root.accent
          font.pixelSize: Style.font.bodySmall
          font.bold: true
        }

        PlainText {
          width: parent.width
          visible: text !== ""
          text: root.bubbleText
          font.pixelSize: Style.font.title
        }

        PlainText {
          width: parent.width
          visible: text !== ""
          opacity: 0.6
          font.pixelSize: Style.font.bodySmall
          text: root.bubbleKind === "confirm" ? strings.t("confirm.hint")
            : root.bubbleKind === "ask" ? strings.t("ask.hint") : ""
        }

        TextField {
          id: input
          width: parent.width
          visible: root.typing
          placeholderText: strings.t("input.placeholder")
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          onVisibleChanged: if (visible) Qt.callLater(function() { input.forceActiveFocus() })
          onAccepted: {
            var text = input.text
            input.text = ""
            root.typing = false
            root.ask(text)
          }
          Keys.onEscapePressed: { input.text = ""; root.typing = false }
        }
      }
    }
  }
}
