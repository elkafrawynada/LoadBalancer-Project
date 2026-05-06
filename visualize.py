import re, glob
log_files = glob.glob('C:/Users/Nada/.gemini/antigravity/brain/*/.system_generated/logs/overview.txt')

def restore(target):
    for log_file in log_files:
        try:
            content = open(log_file, 'r', encoding='utf-8').read()
        except:
            continue
        blocks = re.split(r'call:default_api:write_to_file', content)
        for block in reversed(blocks):
            if target in block:
                
                
