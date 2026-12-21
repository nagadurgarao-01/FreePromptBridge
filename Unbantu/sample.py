import time
import webbrowser
import pyautogui
import subprocess

webbrowser.open("https://chatgpt.com")
time.sleep(2)
pyautogui.write("explain about llm")
pyautogui.press("enter")
time.sleep(4)
pyautogui.click(x=600, y=300)
pyautogui.hotkey('ctrl', 'a')
time.sleep(1)
pyautogui.hotkey('ctrl', 'c')
time.sleep(1)
notepad_path = r"C:\Windows\System32\notepad.exe"
subprocess.Popen([notepad_path])
time.sleep(1)
pyautogui.hotkey('ctrl', 'v')
