# LLM Server Manager

Control server and desktop client for starting, restarting, and stopping multiple **llama.cpp** and **Ollama** instances. Chat apps keep talking to llama.cpp or Ollama on their own ports. This tool only manages those processes.

The `server` and `client` folders are independent. Copy each to a different PC if you want.

## Requirements

- Python 3.10+
- Standard library only (no `pip install`)
- Linux: install Tk for the client, for example `sudo apt install python3-tk`
- llama.cpp `llama-server` and/or `ollama` on the machine that runs the server
- Open the server control port in the firewall if the client is on another PC (default `8765`)

## Server setup

1. Copy the `server` folder to the machine that has the models and GPU.
2. Run `start.bat` (Windows) or `start.sh` (Mac/Linux) once. It creates `config.json` from `config.example.json` and exits.
3. Edit `config.json`:
   - `llama.binary` — path or name of `llama-server`
   - `ollama.binary` — path or name of `ollama`
   - `default_model_folder` — optional default folder shown in new client profiles
   - `token` — shared secret; strongly recommended on a LAN. Put the same value in the client Token field. Required for remote updates.
   - `listen_host` / `listen_port` — where the control API listens (default `0.0.0.0:8765`)
4. Start again with `start.bat` or `start.sh`. On startup the console prints whether auth is enabled (it does not print the token).

## Remote update

After the server build that includes `POST /api/update` is installed once, you can push newer server files from another PC:

```bash
py -3 server/deploy_remote.py http://192.168.178.120:8765 YOUR_TOKEN
```

- Requires a non-empty `token` in the remote `config.json`
- Allowed files: `server.py`, `start.sh`, `start.bat`, `config.example.json`, `fake_llama_server.py`, `smoke_test.py`
- Does not overwrite remote `config.json` (token and paths stay local)
- Restarts the remote server by default (`--no-restart` to skip)

## Client setup

1. Copy the `client` folder to any machine (same PC or another).
2. Copy `profiles.example.json` to `profiles.json` if `profiles.json` is missing.
3. Run `start.bat` or `start.sh`.
4. Set the server IP and port, then **Refresh**.
5. Browse a model folder on the **server** machine, pick a `.gguf`, set the **llama.cpp binary** path on that machine (Browse), set llama.cpp / Ollama listen addresses, then **Start**.

Profiles are saved in `client/profiles.json`. That file and `server/config.json` stay local and are not committed.

## Notes

- Each instance needs its own listen port.
- The model folder path is on the server filesystem, even when the client runs elsewhere.
- Instance stdout/stderr appears in the client output pane for the selected instance.
- Launch args for llama.cpp are a normal argument string (for example `-c 32768 -ngl 99`).
- Launch args for Ollama are optional JSON options for the load request (for example `{"num_ctx": 8192}`).
