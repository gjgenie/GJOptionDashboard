import os

from playwright.sync_api import sync_playwright


auth_dir = ".auth"
state_path = os.path.join(auth_dir, "opstra.json")
os.makedirs(auth_dir, mode=0o700, exist_ok=True)
os.chmod(auth_dir, 0o700)

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=False)
    context = browser.new_context()
    page = context.new_page()
    page.goto("https://opstra.definedge.com/options-simulator")
    print("Log in in the Chromium window. Return here and press Enter to save the session.")
    input()
    context.storage_state(path=state_path)
    os.chmod(state_path, 0o600)
    browser.close()

print("Session saved to .auth/opstra.json")