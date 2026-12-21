import time
import webbrowser
import pyautogui
import subprocess

webbrowser.open("https://chatgpt.com")
time.sleep(2)
pyautogui.write("explain about llm")
pyautogui.press("enter")
time.sleep(6)
pyautogui.click(x=1130, y=930)
pyautogui.scroll(-100)
time.sleep(1)
pyautogui.scroll(-100)
pyautogui.click(x=750, y=815)
time.sleep(1)
notepad_path = r"C:\Windows\System32\notepad.exe"
subprocess.Popen([notepad_path])
time.sleep(1)
pyautogui.hotkey('ctrl', 'v')