"""Read-only screenshot calibration."""
import re, os, shutil
from PIL import Image, ImageOps
from gathering_plan import parse_timer

def engine():
    import pytesseract
    from dotenv import load_dotenv
    load_dotenv()
    candidates=[os.getenv('TESSERACT_PATH'),shutil.which('tesseract')]
    for root in (os.getenv('ProgramFiles'),os.getenv('ProgramFiles(x86)'),os.getenv('LOCALAPPDATA')):
        if root: candidates.extend([os.path.join(root,'Tesseract-OCR','tesseract.exe'),os.path.join(root,'Programs','Tesseract-OCR','tesseract.exe')])
    for path in candidates:
        if path and os.path.isfile(path):
            pytesseract.pytesseract.tesseract_cmd=path; return pytesseract
    raise RuntimeError('Tesseract not found. Install Tesseract OCR or set TESSERACT_PATH.')

def read_reference(image, kind):
    ocr=engine(); image=image.convert('RGB'); w,h=image.size
    if kind=='capacity' and w/h<0.8:
        image=image.crop((int(w*.32),0,int(w*.82),int(h*.07)))
    elif kind in ('timer','capacity'):
        box={'timer':(1015,502,1210,525),'capacity':(1580,130,1635,160)}[kind]
        image=image.crop(tuple(round(x*(w/1649 if i%2==0 else h/927)) for i,x in enumerate(box)))
    elif kind=='timer crop':
        image=image.crop((int(w*.46),int(h*.73),int(w*.81),int(h*.90)))
    elif kind=='level crop':
        image=image.crop((int(w*.48),0,int(w*.97),int(h*.30)))
    if kind=='level crop':
        digit=image.crop((int(w*.72)-int(w*.48),0,int(w*.90)-int(w*.48),image.height)).convert('L')
        digit=ImageOps.autocontrast(digit.resize((digit.width*5,digit.height*5)))
        digit_text=ocr.image_to_string(digit,config='--psm 7 -c tessedit_char_whitelist=678',timeout=8).strip()
    else: digit_text=''
    gray=ImageOps.autocontrast(image.convert('L').resize((image.width*4,image.height*4)))
    variants=[gray,ImageOps.invert(gray),gray.point(lambda p:255 if p>150 else 0),gray.point(lambda p:255 if p>100 else 0)]
    raw=[]
    for variant in variants:
        for psm in (7,8,13):
            config=f'--psm {psm}'
            if kind=='capacity': config+=' -c tessedit_char_whitelist=01234567/'
            text=ocr.image_to_string(ImageOps.expand(variant,border=12,fill=255),config=config,timeout=8).strip(); raw.append(text)
            if kind.startswith('timer'):
                match=re.search(r'\b\d{1,3}:\d{2}:\d{2}\b',text)
                if match:
                    try: parse_timer(match.group()); return match.group()
                    except ValueError: pass
            elif kind=='capacity':
                match=re.fullmatch(r'([0-7])\s*/\s*([1-7])',text)
                if match and int(match[1])<=int(match[2]): return match[1]+'/'+match[2]
            else:
                match=re.search(r'\b([678])\b',text)
                if match: return match.group(1)
    if kind=='level crop' and digit_text in ('6','7','8'): return digit_text
    raise ValueError(f'{kind} not recognized; OCR attempts: {raw!r}')
