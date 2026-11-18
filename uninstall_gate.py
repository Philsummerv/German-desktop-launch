"""Remove the scheduled tasks, restore Task Manager, optionally delete the stored API key."""
from german_gate import config, lockdown, scheduler

for m in scheduler.uninstall():
    print(m)
lockdown.restore_task_manager()
print("Task Manager policy restored.")
if input("Delete the stored API key too? [y/N] ").strip().lower().startswith("y"):
    import keyring

    try:
        keyring.delete_password(config.KEYRING_SERVICE, config.KEYRING_USER)
        print("Key deleted.")
    except Exception as e:
        print(f"Nothing deleted ({e}).")
print(f"Your progress is kept in {config.DATA_DIR} - delete that folder to remove everything.")
