import segno

url = "https://google.com/events/"
outname = "output-qrcode.svg"
qrcode = segno.make(url)
qrcode.save(outname, scale=20, border=2)
print(f"generated qr code {outname=}")
