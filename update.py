import subprocess

print("URL: ", end="", flush=True)
url = input()
with open("url.txt", "w") as file:
    file.write(url)
subprocess.run(['git', 'add', '*'])
subprocess.run(['git', 'commit', '-m', '"update base"'])
subprocess.run(['git', 'push', '-u', 'origin', 'main'])