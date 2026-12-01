#!/usr/bin/env python3
"""Small stdio MCP proxy for clients without remote MCP support."""
import json,os,sys,uuid,urllib.request
URL=os.getenv('TAROT_MCP_URL','https://tarot.maxime-she.site/mcp');DEVICE=os.getenv('TAROT_DEVICE_ID',str(uuid.uuid4()))
for line in sys.stdin:
 try:
  data=line.encode();req=urllib.request.Request(URL,data=data,headers={'content-type':'application/json','x-device-id':DEVICE});print(urllib.request.urlopen(req,timeout=180).read().decode(),flush=True)
 except Exception as e:
  mid=None
  try:mid=json.loads(line).get('id')
  except:pass
  print(json.dumps({'jsonrpc':'2.0','id':mid,'error':{'code':-32000,'message':str(e)}}),flush=True)
