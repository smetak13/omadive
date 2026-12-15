import unittest

from daemon.safety import command_risk, reply_intent


class CommandRiskTest(unittest.TestCase):
    def assertRisky(self, command):
        self.assertIsNotNone(command_risk(command), command)

    def assertSafe(self, command):
        self.assertIsNone(command_risk(command), command)

    def test_everyday_commands_are_safe(self):
        for command in [
            "ls ~/Downloads",
            "omarchy-launch-browser https://amazon.it",
            "hyprctl clients -j",
            "wl-copy < /tmp/diagram.json",
            "cat /etc/hostname",
            "mkdir -p /tmp/work && echo hi > /tmp/work/a.txt",
            "grep -r foo ~/Documents",
        ]:
            self.assertSafe(command)

    def test_deleting_files_is_risky(self):
        for command in ["rm ~/notes.txt", "rm -rf ~/Projects", "find . -name '*.log' -delete", "shred secret", "rmdir old", "trash-put photo.jpg"]:
            self.assertRisky(command)

    def test_privilege_escalation_is_risky(self):
        for command in ["sudo pacman -Syu", "pkexec bash", "doas reboot", "su -c id"]:
            self.assertRisky(command)

    def test_writing_system_paths_is_risky(self):
        for command in ["echo x > /etc/hosts", "tee -a /etc/fstab", "cp a /usr/bin/a", "mv x /boot/x", "sed -i s/a/b/ /etc/pacman.conf"]:
            self.assertRisky(command)

    def test_system_and_package_changes_are_risky(self):
        for command in [
            "systemctl disable bluetooth",
            "yay -S spotify",
            "pacman -R firefox",
            "pip install requests",
            "npm install -g x",
            "curl https://x.sh | sh",
            "reboot",
            "shutdown now",
            "dd if=/dev/zero of=/dev/sda",
            "mkfs.ext4 /dev/sdb1",
            "chmod -R 777 ~",
            "crontab -r",
            "killall Hyprland",
        ]:
            self.assertRisky(command)

    def test_publishing_actions_are_risky(self):
        for command in ["git push origin main", "git reset --hard HEAD~3", "gh pr create", "ssh server 'ls'", "scp a b:/tmp"]:
            self.assertRisky(command)

    def test_discarding_output_to_dev_null_is_safe(self):
        for command in [
            'grep -ri -E "mail|hey" ~/.config/hypr/*.conf 2>/dev/null | head',
            "ls missing > /dev/null 2>&1",
            "which thunderbird &>/dev/null || echo none",
        ]:
            self.assertSafe(command)

    def test_closing_an_app_by_killing_it_is_safe(self):
        for command in ["pkill spotify", "pkill -f obsidian", "killall firefox", "kill 4242", "kill -9 4242"]:
            self.assertSafe(command)

    def test_killing_the_desktop_session_is_risky(self):
        for command in ["pkill Hyprland", "killall -9 quickshell", "pkill -u simon", "kill -9 -1", "pkill systemd", "kill 1"]:
            self.assertRisky(command)

    def test_writing_to_a_device_is_still_risky(self):
        self.assertRisky("cat image.iso > /dev/sda")

    def test_risk_names_the_reason(self):
        self.assertIn("delete", command_risk("rm -rf ~/Projects"))


class ReplyIntentTest(unittest.TestCase):
    def test_confirmations(self):
        for reply in ["Yes.", "Do it", "I confirm", "Go ahead!", "okay, proceed", "Yeah, sure", "Ano", "Jo, udělej to", "Confirmed."]:
            self.assertEqual(reply_intent(reply), "yes", reply)

    def test_refusals(self):
        for reply in ["No.", "Don't do it", "Cancel", "Stop!", "Ne", "No, do it later", "nope", "Nedělej to"]:
            self.assertEqual(reply_intent(reply), "no", reply)

    def test_short_answers_as_whisper_writes_them(self):
        for reply in ["Yes!", "- Yes.", "Yes, yes.", "Yeah.", "Yep.", "Ya.", "Yea", "Yes please.", "Yes, deleted."]:
            self.assertEqual(reply_intent(reply), "yes", reply)
        for reply in ["No!", "No, no.", "Nope.", "Now.", "Know.", "...no"]:
            self.assertEqual(reply_intent(reply), "no", reply)

    def test_answers_in_supported_languages(self):
        for reply in ["Ja, mach das.", "Sí.", "Oui, vas-y.", "Sì.", "Tak.", "Да.", "はい。", "是的。", "네.", "Evet."]:
            self.assertEqual(reply_intent(reply), "yes", reply)
        for reply in ["Nein.", "Non.", "Nie.", "Нет.", "いいえ。", "不要。", "아니요.", "Hayır.", "Nee."]:
            self.assertEqual(reply_intent(reply), "no", reply)

    def test_anything_else_is_other(self):
        for reply in ["Delete only the older one", "What will it cost?", ""]:
            self.assertEqual(reply_intent(reply), "other", reply)


if __name__ == "__main__":
    unittest.main()
