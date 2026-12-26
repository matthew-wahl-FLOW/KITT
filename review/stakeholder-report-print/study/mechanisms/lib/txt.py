# python -I txt.py file.html : text of a drawn page
import re,io,sys
sys.stdout.reconfigure(encoding='utf-8')
h=io.open(sys.argv[1],encoding='utf-8').read()
h=re.sub(r'<style>.*?</style>','',h,flags=re.S);h=re.sub(r'</t[dh]>',' | ',h)
h=re.sub(r'<section','\n=====PAGE\n<section',h)
h=re.sub(r'</(text|li|h1|h2|p|div|tr)>','\n',h);h=re.sub(r'<[^>]+>','',h);h=re.sub(r'\n\s*\n+','\n',h)
print(h)
