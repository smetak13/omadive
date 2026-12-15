import QtQuick
import qs.Commons
import qs.Ui

BarWidget {
  id: root

  moduleName: "smetak13.omadive"

  readonly property bool orbShown: !!(bar && bar.shell && bar.shell.openPanelIds)
    && bar.shell.openPanelIds[moduleName] === true

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    active: root.orbShown
    tooltipText: strings.t("tooltip")
    text: "\u{F0674}"

    onPressed: function(mouseButton) {
      if (mouseButton !== Qt.LeftButton || !root.bar || !root.bar.shell) return
      root.bar.shell.toggle(root.moduleName, "{}")
    }
  }
}
