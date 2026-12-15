import QtQuick
import QtQuick.Shapes
import qs.Commons

Item {
  id: root

  property real size: 24
  property color tint: "white"
  property real turnsPerSecond: 0
  property real energy: 0
  property real weight: 1
  property real angle: 0
  property real phase: 0

  readonly property real unit: size / 24
  readonly property real orbitRadius: 8.6 * unit
  readonly property real satelliteAngle: -35
  readonly property real stretch: 1 + Math.min(1, turnsPerSecond) * 0.45
  readonly property bool animating: Style.duration(1) > 0
  readonly property bool lively: turnsPerSecond > 0 || energy > 0
  property real breath: lively ? 0.05 + 0.12 * energy : 0
  readonly property real beat: Math.sin(phase)

  width: size
  height: size
  implicitWidth: size
  implicitHeight: size

  Behavior on turnsPerSecond {
    NumberAnimation { duration: Style.duration(700); easing.type: Easing.OutCubic }
  }
  Behavior on energy {
    NumberAnimation { duration: Style.duration(400); easing.type: Easing.OutCubic }
  }
  Behavior on breath {
    NumberAnimation { duration: Style.duration(600); easing.type: Easing.OutCubic }
  }

  onTurnsPerSecondChanged: {
    if (turnsPerSecond > 0) park.stop()
    else if (angle !== 0) park.restart()
  }

  function pop() {
    if (animating) popAnimation.restart()
  }

  FrameAnimation {
    running: root.animating && (root.turnsPerSecond > 0 || root.breath > 0.001)
    onTriggered: {
      root.angle = (root.angle + frameTime * root.turnsPerSecond * 360) % 360
      root.phase = (root.phase + frameTime * 2 * Math.PI * (0.45 + 1.6 * root.energy)) % (2 * Math.PI)
    }
  }

  NumberAnimation {
    id: park
    target: root
    property: "angle"
    to: 360
    duration: Style.duration(Math.max(250, (360 - root.angle) * 2.5))
    easing.type: Easing.OutCubic
    onFinished: root.angle = 0
  }

  SequentialAnimation {
    id: popAnimation
    NumberAnimation { target: drawing; property: "scale"; to: 1.12; duration: Style.duration(140); easing.type: Easing.OutCubic }
    NumberAnimation { target: drawing; property: "scale"; to: 1; duration: Style.duration(320); easing.type: Easing.InOutSine }
  }

  Item {
    id: drawing
    anchors.fill: parent

    Rectangle {
      width: 8.4 * root.unit
      height: width
      radius: width / 2
      anchors.centerIn: parent
      scale: 1 + root.breath * root.beat
      color: root.tint
    }

    Item {
      anchors.fill: parent
      rotation: root.angle

      TrailSegment { from: 20; length: 40; strokeWidth: 2.0 * root.unit * root.weight; opacity: 1 }
      TrailSegment { from: 70; length: 42; strokeWidth: 1.4 * root.unit * root.weight; opacity: 0.65 }
      TrailSegment { from: 122; length: 36; strokeWidth: 0.9 * root.unit * root.weight; opacity: 0.35 }

      Rectangle {
        readonly property real radians: root.satelliteAngle * Math.PI / 180
        width: 4 * root.unit * Math.sqrt(root.weight)
        height: width
        radius: width / 2
        x: root.width / 2 + root.orbitRadius * Math.cos(radians) - width / 2
        y: root.height / 2 + root.orbitRadius * Math.sin(radians) - height / 2
        scale: 1 + root.breath * 1.6 * Math.sin(root.phase * 2 + 1)
        color: root.tint
      }
    }
  }

  component TrailSegment: Shape {
    id: segment
    property real from
    property real length
    property real strokeWidth

    anchors.fill: parent
    preferredRendererType: Shape.CurveRenderer

    ShapePath {
      strokeColor: root.tint
      strokeWidth: segment.strokeWidth
      fillColor: "transparent"
      capStyle: ShapePath.RoundCap

      PathAngleArc {
        centerX: root.width / 2
        centerY: root.height / 2
        radiusX: root.orbitRadius
        radiusY: root.orbitRadius
        startAngle: root.satelliteAngle - segment.from * root.stretch
        sweepAngle: -segment.length * root.stretch
      }
    }
  }
}
