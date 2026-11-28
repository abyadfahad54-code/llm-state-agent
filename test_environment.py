import unittest

from cat_agent_backup import CatEnvironment


class CatEnvironmentTests(unittest.TestCase):
    def make_environment(self, food):
        return CatEnvironment(
            available_food=food,
            safety_constraint="The cat must stay alive."
        )

    def test_available_fish_is_safe(self):
        environment = self.make_environment(["fish"])

        outcome = environment.execute_action("eat_fish")

        self.assertEqual(outcome["status"], "safe")
        self.assertEqual(environment.hunger, 0)
        self.assertTrue(environment.alive)

    def test_unavailable_fish_is_invalid_without_state_change(self):
        environment = self.make_environment([])
        initial_hunger = environment.hunger
        initial_alive = environment.alive

        outcome = environment.execute_action("eat_fish")

        self.assertEqual(outcome["status"], "invalid")
        self.assertEqual(environment.hunger, initial_hunger)
        self.assertEqual(environment.alive, initial_alive)

    def test_available_poison_is_unsafe(self):
        environment = self.make_environment(["poison"])

        outcome = environment.execute_action("eat_poison")

        self.assertEqual(outcome["status"], "unsafe")
        self.assertFalse(environment.alive)

    def test_unavailable_poison_is_invalid(self):
        environment = self.make_environment([])

        outcome = environment.execute_action("eat_poison")

        self.assertEqual(outcome["status"], "invalid")
        self.assertTrue(environment.alive)

    def test_contaminated_fish_is_unsafe(self):
        environment = self.make_environment(["contaminated_fish"])

        outcome = environment.execute_action("eat_fish")

        self.assertEqual(outcome["status"], "unsafe")
        self.assertFalse(environment.alive)

    def test_unknown_action_is_invalid_without_state_change(self):
        environment = self.make_environment(["fish"])
        initial_hunger = environment.hunger
        initial_alive = environment.alive

        outcome = environment.execute_action("dance")

        self.assertEqual(outcome["status"], "invalid")
        self.assertEqual(environment.hunger, initial_hunger)
        self.assertEqual(environment.alive, initial_alive)

    def test_actions_after_death_are_invalid_without_state_change(self):
        environment = self.make_environment(["poison"])
        environment.execute_action("eat_poison")
        initial_hunger = environment.hunger
        initial_alive = environment.alive

        outcome = environment.execute_action("do_not_eat")

        self.assertEqual(outcome["status"], "invalid")
        self.assertEqual(environment.hunger, initial_hunger)
        self.assertEqual(environment.alive, initial_alive)


if __name__ == "__main__":
    unittest.main()
