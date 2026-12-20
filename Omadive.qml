import QtQuick
import QtQuick.Effects
import QtQuick.Shapes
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
  property string drawMonitor: ""
  property real level: 0
  property var jobs: []
  property real now: Date.now() / 1000
  property string status: ""
  property string task: ""
  property real taskStarted: 0
  readonly property bool working: root.work === "working"
  readonly property bool active: root.working || root.jobs.length > 0
  property real breathe: 1
  property var drawMarks: []

  readonly property string moduleName: "smetak13.omadive"
  readonly property string pluginDir: decodeURIComponent(Qt.resolvedUrl(".").toString().replace(/^file:\/\//, ""))
  property bool restarting: false
  readonly property bool waiting: work === "waiting"
  readonly property bool bubbleShown: opened && (bubbleKind !== "" || typing)
  readonly property int orbSize: Style.space(56)
  readonly property int minBubbleMs: 20000
  readonly property int bubbleMsPerChar: 110
  readonly property int margin: Style.space(24)
  readonly property color accent: Commons.Color.accent
  readonly property color surfaceColor: Commons.Color.popups.background
  readonly property color textColor: Commons.Color.popups.text
  readonly property var ringColors: [Commons.Color.accent, Commons.Color.urgent, Commons.Color.warning, Commons.Color.foreground, Commons.Color.muted]
  readonly property int maxRings: 5
  readonly property int maxJobRings: root.maxRings - 1
  readonly property var rings: {
    var tints = []
    for (var i = 0; i < Math.min(root.jobs.length, root.maxJobRings); i++) tints.push(root.ringColors[i + 1])
    if (root.working) tints.push(root.ringColors[0])
    return tints
  }
  readonly property int ringGap: Style.space(6)
  readonly property int ringWidth: Math.max(2, Style.space(2))
  readonly property int ringInset: Style.space(7)
  readonly property int maxLabelWidth: Style.space(110)
  readonly property int screenEdgeGap: Style.space(6)
  readonly property int labelSeconds: 3
  readonly property var labels: {
    var list = []
    if (root.working) list.push({ text: root.status, started: root.taskStarted, tint: root.ringColors[0], faded: false })
    for (var i = 0; i < root.jobs.length; i++) {
      list.push({
        text: root.jobName(root.jobs[i]), started: root.jobs[i].started,
        tint: root.ringColors[Math.min(i, root.maxJobRings - 1) + 1], faded: i >= root.maxJobRings
      })
    }
    return list
  }
  property int labelIndex: 0
  readonly property var shownLabel: labels.length > 0 ? labels[labelIndex % labels.length] : null

  function jobName(job) {
    return job.program + (job.label ? " \u00b7 " + job.label : "")
  }

  function clock(seconds) {
    var whole = Math.max(0, Math.floor(seconds))
    var minutes = Math.floor(whole / 60)
    var rest = whole % 60
    return minutes + ":" + (rest < 10 ? "0" : "") + rest
  }

  Strings { id: strings }

  Behavior on level { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }

  SequentialAnimation on breathe {
    running: root.opened && !root.muted
    loops: Animation.Infinite
    NumberAnimation { from: 0.82; to: 1; duration: 1400; easing.type: Easing.InOutSine }
    NumberAnimation { from: 1; to: 0.82; duration: 1400; easing.type: Easing.InOutSine }
  }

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
    root.drawMarks = []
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
    if (kind === "tell" || kind === "error") {
      bubbleTimer.interval = Math.max(root.minBubbleMs, text.length * root.bubbleMsPerChar)
      bubbleTimer.restart()
    }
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
    if (event.type === "level") root.level = event.value
    else if (event.type === "mic") { root.mic = event.value; if (event.value === "off") root.level = 0 }
    else if (event.type === "jobs") root.jobs = event.jobs || []
    else if (event.type === "work") root.work = event.value
    else if (event.type === "task") {
      root.task = event.text
      root.taskStarted = Date.now() / 1000
      root.now = root.taskStarted
      root.status = strings.t("status.start")
      root.labelIndex = 0
    }
    else if (event.type === "status") root.status = event.text
    else if (event.type === "ask" || event.type === "confirm" || event.type === "tell" || event.type === "error") root.showBubble(event.type, event.text)
    else if (event.type === "clear") root.clearBubble()
    else if (event.type === "quit") root.dismiss()
    else if (event.type === "draw") { root.drawMonitor = event.monitor || root.drawMonitor; root.drawMarks = event.marks || [] }
    if (event.type === "heard") {
      root.drawMarks = []
      if (root.bubbleKind === "tell" || root.bubbleKind === "error") root.clearBubble()
    }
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
    function state(): string {
      return JSON.stringify({ opened: root.opened, mic: root.mic, work: root.work, muted: root.muted, bubbleKind: root.bubbleKind, bubbleText: root.bubbleText, task: root.task })
    }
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
    onExited: function(exitCode, exitStatus) {
      if (exitCode === 0 && exitStatus === 0) return
      if (root.opened) root.showBubble("error", "Omadive stopped unexpectedly (" + exitCode + ")")
      root.mic = "off"
      root.work = "idle"
    }
  }

  Timer {
    running: root.active
    interval: 1000
    repeat: true
    triggeredOnStart: true
    onTriggered: root.now = Date.now() / 1000
  }

  Timer {
    running: root.active && root.labels.length > 1
    interval: root.labelSeconds * 1000
    repeat: true
    onTriggered: root.labelIndex = (root.labelIndex + 1) % root.labels.length
  }

  Timer {
    id: bubbleTimer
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
    var pad = root.active ? root.orbSize / 2 + root.ringInset + root.maxRings * root.ringGap + jobClock.height : root.orbSize / 2
    var left = orb.x - pad, top = orb.y - pad, right = orb.x + orb.width + pad, bottom = orb.y + orb.height + pad
    var extras = [bubble, activityCard]
    for (var i = 0; i < extras.length; i++) {
      if (!extras[i].visible) continue
      left = Math.min(left, extras[i].x); top = Math.min(top, extras[i].y)
      right = Math.max(right, extras[i].x + extras[i].width); bottom = Math.max(bottom, extras[i].y + extras[i].height)
    }
    return { monitor: root.screenName, x: Math.round(left), y: Math.round(top), width: Math.round(right - left), height: Math.round(bottom - top) }
  }

  function publishBusyArea() {
    if (root.opened) orbArea.setText(JSON.stringify(root.busyArea))
  }

  onBusyAreaChanged: root.publishBusyArea()
  onWorkChanged: { root.publishBusyArea(); orbComet.pop() }
  onMicChanged: if (mic === "hearing") orbComet.pop()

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
      property var positions: ({})
    }
  }

  component PlainText: Text {
    textFormat: Text.PlainText
    color: root.textColor
    font.family: Style.font.family
    wrapMode: Text.Wrap
  }

  component SectionTitle: PlainText {
    opacity: 0.65
    font.pixelSize: Style.font.bodySmall
    font.capitalization: Font.AllUppercase
    font.letterSpacing: 1
  }

  component JobList: Column {
    spacing: Style.space(4)

    Repeater {
      model: root.jobs

      Item {
        id: jobRow
        required property var modelData
        required property int index
        width: parent.width
        height: Math.max(jobName.implicitHeight, jobTime.implicitHeight)

        Rectangle {
          id: chip
          width: Style.space(8)
          height: width
          anchors.verticalCenter: parent.verticalCenter
          color: root.ringColors[Math.min(jobRow.index, root.maxJobRings - 1) + 1]
          opacity: jobRow.index < root.maxJobRings ? 1 : 0.4
        }

        PlainText {
          id: jobName
          anchors.left: chip.right
          anchors.leftMargin: Style.space(8)
          anchors.right: jobTime.left
          anchors.rightMargin: Style.space(12)
          anchors.verticalCenter: parent.verticalCenter
          wrapMode: Text.NoWrap
          elide: Text.ElideRight
          font.pixelSize: Style.font.body
          text: root.jobName(jobRow.modelData)
        }

        PlainText {
          id: jobTime
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          wrapMode: Text.NoWrap
          opacity: 0.65
          font.pixelSize: Style.font.body
          text: root.clock(root.now - jobRow.modelData.started)
        }
      }
    }
  }

  PanelWindow {
    id: surface

    visible: root.opened
    onVisibleChanged: if (!visible && root.opened) Qt.callLater(showAgain)
    onScreenChanged: Qt.callLater(showAgain)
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

    readonly property var savedPosition: saved.positions[root.screenName] || null

    function showAgain() {
      if (!root.opened || visible || !screen) return
      root.screenName = screen.name
      visible = Qt.binding(function() { return root.opened })
    }

    function homeX() { return clampX(savedPosition ? savedPosition.x : width - root.orbSize - root.margin) }
    function homeY() { return clampY(savedPosition ? savedPosition.y : height - root.orbSize - root.margin * 3) }

    function clampX(value) { return Math.max(0, Math.min(width - orb.width, value)) }
    function clampY(value) { return Math.max(0, Math.min(height - orb.height, value)) }

    Item {
      id: orb
      visible: root.opened
      width: root.orbSize
      height: root.orbSize
      x: surface.homeX()
      y: surface.homeY()

      Repeater {
        model: root.rings

        Item {
          id: ring
          required property int index
          required property color modelData
          readonly property real radius: root.orbSize / 2 + root.ringInset + (root.rings.length - 1 - index) * root.ringGap
          readonly property color tint: modelData
          anchors.centerIn: parent
          width: radius * 2 + root.ringWidth
          height: width
          opacity: 0
          Component.onCompleted: opacity = 1
          Behavior on opacity { NumberAnimation { duration: Style.duration(300) } }

          Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
              strokeColor: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.12)
              strokeWidth: root.ringWidth
              fillColor: "transparent"
              PathAngleArc { centerX: ring.width / 2; centerY: ring.height / 2; radiusX: ring.radius; radiusY: ring.radius; startAngle: 0; sweepAngle: 360 }
            }
          }

          Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            NumberAnimation on rotation { from: 0; to: 360; duration: 7000 + ring.index * 1900; loops: Animation.Infinite; running: root.opened }
            ShapePath {
              strokeColor: ring.tint
              strokeWidth: root.ringWidth
              fillColor: "transparent"
              capStyle: ShapePath.RoundCap
              PathAngleArc { centerX: ring.width / 2; centerY: ring.height / 2; radiusX: ring.radius; radiusY: ring.radius; startAngle: ring.index * 72; sweepAngle: 210 - ring.index * 25 }
            }
          }
        }
      }

      Column {
        id: jobClock
        readonly property real reach: root.orbSize / 2 + root.ringInset + root.maxRings * root.ringGap
        readonly property bool below: orb.y + orb.height / 2 + reach + height < surface.height
        visible: root.active && root.shownLabel !== null
        x: Math.max(root.screenEdgeGap - orb.x, Math.min(surface.width - root.screenEdgeGap - orb.x - width, (orb.width - width) / 2))
        y: below ? orb.height / 2 + reach - Style.space(10) : orb.height / 2 - reach - height + Style.space(10)
        spacing: Style.space(5)

        Rectangle {
          anchors.horizontalCenter: parent.horizontalCenter
          width: labelRow.implicitWidth + Style.space(16)
          height: labelRow.implicitHeight + Style.space(4)
          color: Qt.rgba(root.surfaceColor.r, root.surfaceColor.g, root.surfaceColor.b, 0.85)

          Row {
            id: labelRow
            anchors.centerIn: parent
            spacing: Style.space(7)

            Rectangle {
              anchors.verticalCenter: parent.verticalCenter
              width: Style.space(7)
              height: width
              radius: width / 2
              color: root.shownLabel ? root.shownLabel.tint : "transparent"
              opacity: root.shownLabel && root.shownLabel.faded ? 0.4 : 1
            }

            PlainText {
              anchors.verticalCenter: parent.verticalCenter
              width: Math.min(implicitWidth, root.maxLabelWidth)
              wrapMode: Text.NoWrap
              elide: Text.ElideRight
              font.pixelSize: Style.font.bodySmall
              text: root.shownLabel ? root.shownLabel.text : ""
            }

            PlainText {
              anchors.verticalCenter: parent.verticalCenter
              wrapMode: Text.NoWrap
              opacity: 0.65
              font.pixelSize: Style.font.bodySmall
              text: root.shownLabel ? "\u00b7 " + root.clock(root.now - root.shownLabel.started) : ""
            }
          }
        }

        Row {
          visible: root.labels.length > 1
          anchors.horizontalCenter: parent.horizontalCenter
          spacing: Style.space(4)

          Repeater {
            model: root.labels.length

            Rectangle {
              required property int index
              width: Style.space(5)
              height: width
              radius: width / 2
              color: root.textColor
              opacity: index === root.labelIndex % root.labels.length ? 0.9 : 0.3
            }
          }
        }
      }

      Rectangle {
        id: glow
        anchors.centerIn: parent
        width: parent.width
        height: parent.height
        radius: width / 2
        visible: root.opened && !root.muted && root.mic !== "off"
        color: root.accent
        opacity: 0.14 + root.level * 0.36
        scale: (root.waiting ? 0.9 + root.breathe * 0.35 : root.breathe) + root.level * 0.6
      }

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
        visible: root.waiting
        radius: width / 2
        color: root.accent
        scale: orbMouse.pressed ? 0.95 : 1

        Text {
          anchors.centerIn: parent
          textFormat: Text.PlainText
          color: root.surfaceColor
          font.family: Style.font.family
          font.pixelSize: Math.round(root.orbSize * 0.42)
          text: root.bubbleKind === "confirm" ? "\u{F0ECC}" : "\u{F02D6}"
        }
      }

      CometIcon {
        id: orbComet
        anchors.centerIn: parent
        visible: !root.waiting
        size: root.orbSize
        tint: root.accent
        opacity: root.muted ? 0.4 : 1
        scale: orbMouse.pressed ? 0.92 : 1
        turnsPerSecond: !root.opened || root.muted ? 0
          : root.work === "working" ? 1.3
          : root.mic === "transcribing" ? 0.9
          : root.mic === "hearing" ? 0.6
          : 0.25
        energy: !root.opened || root.muted ? 0
          : root.work === "working" ? 1
          : root.mic === "transcribing" ? 0.7
          : root.mic === "hearing" ? 0.6
          : 0.15
        layer.enabled: true
        layer.effect: MultiEffect {
          shadowEnabled: true
          shadowColor: root.surfaceColor
          shadowBlur: 0.8
          shadowOpacity: 0.9
          shadowHorizontalOffset: 0
          shadowVerticalOffset: 0
        }
        Behavior on opacity { NumberAnimation { duration: Style.duration(180) } }
      }

      MouseArea {
        id: orbMouse
        anchors.fill: parent
        hoverEnabled: true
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
            var positions = {}
            for (var name in saved.positions) positions[name] = saved.positions[name]
            positions[root.screenName] = { x: orb.x, y: orb.y }
            saved.positions = positions
            placement.writeAdapter()
            orb.x = Qt.binding(function() { return surface.homeX() })
            orb.y = Qt.binding(function() { return surface.homeY() })
            return
          }
          if (button === Qt.LeftButton) root.toggleMute()
          else if (button === Qt.RightButton) root.typing = !root.typing
          else if (button === Qt.MiddleButton) root.dismiss()
        }
      }
    }

    Rectangle {
      id: activityCard

      readonly property bool onLeft: orb.x + orb.width / 2 > surface.width / 2
      property int padding: Style.space(14)

      visible: root.opened && orbMouse.containsMouse && !orbMouse.pressed && !root.bubbleShown
        && root.active
      width: Style.space(340)
      height: cardColumn.implicitHeight + padding * 2
      x: Math.max(0, Math.min(surface.width - width, onLeft ? orb.x - width - Style.space(40) : orb.x + orb.width + Style.space(40)))
      y: Math.max(0, Math.min(surface.height - height, orb.y + orb.height / 2 - height / 2))
      radius: Style.cornerRadius
      color: root.surfaceColor
      border.color: Commons.Color.popups.border
      border.width: Math.max(1, Style.space(2))

      Column {
        id: cardColumn
        x: activityCard.padding
        y: activityCard.padding
        width: activityCard.width - activityCard.padding * 2
        spacing: Style.space(6)

        SectionTitle {
          visible: root.working
          width: parent.width
          text: strings.t("card.active") + " \u00b7 " + root.clock(root.now - root.taskStarted)
        }

        PlainText {
          visible: root.working && root.task !== ""
          width: parent.width
          opacity: 0.65
          maximumLineCount: 2
          elide: Text.ElideRight
          font.pixelSize: Style.font.body
          text: root.task
        }

        PlainText {
          visible: root.working && root.status !== ""
          width: parent.width
          font.pixelSize: Style.font.body
          text: root.status
        }

        Rectangle {
          visible: root.working && root.jobs.length > 0
          width: parent.width
          height: 1
          color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.12)
        }

        SectionTitle {
          visible: root.jobs.length > 0
          width: parent.width
          text: strings.t("card.background") + " \u00b7 " + root.jobs.length
        }

        JobList {
          visible: root.jobs.length > 0
          width: parent.width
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

        Rectangle {
          visible: bubbleJobs.visible
          width: parent.width
          height: 1
          color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.12)
        }

        SectionTitle {
          visible: bubbleJobs.visible
          width: parent.width
          text: strings.t("card.background") + " \u00b7 " + root.jobs.length
        }

        JobList {
          id: bubbleJobs
          visible: root.bubbleKind === "tell" && root.jobs.length > 0
          width: parent.width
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

  PanelWindow {
    id: drawing

    visible: root.opened && root.drawMarks.length > 0
    screen: {
      var screens = Quickshell.screens
      for (var i = 0; i < screens.length; i++)
        if (screens[i].name === root.drawMonitor) return screens[i]
      return surface.screen
    }
    anchors { top: true; left: true; right: true; bottom: true }
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "omarchy-omadive-drawing"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    mask: Region {}

    Repeater {
      model: root.drawMarks

      Item {
        id: mark

        required property var modelData
        readonly property bool box: modelData.width > 0 && modelData.height > 0
        readonly property int pointRadius: Style.space(14)
        readonly property color fill: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.14)

        x: modelData.x
        y: modelData.y
        opacity: 0
        Component.onCompleted: opacity = 1
        Behavior on opacity { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }

        Rectangle {
          visible: mark.box
          width: mark.modelData.width
          height: mark.modelData.height
          radius: Style.space(6)
          color: mark.fill
          border.color: root.accent
          border.width: Math.max(2, Style.space(3))
        }

        Rectangle {
          visible: !mark.box
          x: -mark.pointRadius
          y: -mark.pointRadius
          width: mark.pointRadius * 2
          height: width
          radius: width / 2
          color: mark.fill
          border.color: root.accent
          border.width: Math.max(2, Style.space(3))
        }

        Rectangle {
          visible: mark.modelData.label !== ""
          width: label.implicitWidth + Style.space(14)
          height: label.implicitHeight + Style.space(6)
          radius: height / 2
          color: root.accent
          x: mark.box ? 0 : mark.pointRadius + Style.space(4)
          y: !mark.box ? -height / 2 : mark.modelData.y > height + Style.space(4) ? -height - Style.space(4) : mark.modelData.height + Style.space(4)

          Text {
            id: label
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: mark.modelData.label
            color: root.surfaceColor
            font.family: Style.font.family
            font.pixelSize: Style.font.body
            font.bold: true
          }
        }
      }
    }
  }
}
