import subprocess


def thumbnail(path, out):
    subprocess.run(["convert", path, "-resize", "64x64", out], check=True)
