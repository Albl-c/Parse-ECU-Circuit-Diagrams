import requests
import time
 
url = "https://llm-api001.bshg.com.cn/llm-gde-aiteam/compatible-mode/v1/chat/completions"
api_key = "dSnMIilm7m0YVqSu"
 
headers = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {api_key}"
}
 
data = {
    "model": "qwen3.6-plus",
    "messages": [
        {"role": "user", "content": "你好"}
    ]
}
 
start_time = time.perf_counter()
 
try:
    resp = requests.post(url, headers=headers, json=data, timeout=60)
    resp.raise_for_status()
 
    result = resp.json()
    print(result)
 
except requests.exceptions.RequestException as e:
    print("请求失败:", e)
 
finally:
    end_time = time.perf_counter()
    elapsed_time = end_time - start_time
    print(f"请求耗时: {elapsed_time:.3f} 秒")