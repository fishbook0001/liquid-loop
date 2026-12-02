#!/usr/bin/env python3
"""
液环5大洞察HTTP API服务（独立包装层）
将5个新模块的功能暴露为REST API端点，运行在8791端口，作为8790 MCP服务的补充。

5大洞察：
1. 生成式记忆检索（GenerativeRecall）
2. 赫布关联引擎（HebbianAssociation）
3. 记忆再生抗衰指标（RegenerationMetrics）
4. 双引擎监控架构（DualEngineMonitor）
5. LNN设计原则（文档，见docs/LNN_DESIGN_PRINCIPLES.md）

使用方式：
  python3 liquid_loop_5insights_api.py --port 8791
  curl http://127.0.0.1:8791/health
  curl -X POST http://127.0.0.1:8791/api/v1/recall -H "Content-Type: application/json" -d '{"cue":"赫布法则","memories":[]}'
"""
import sys
import os
import json
import argparse
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime

# 添加液环核心库路径
# 2026-09-03 订正：原为 dirname(dirname(__file__)) = /Users/feixubuke，而核心包
# 实际在 /Users/feixubuke/liquid-loop/liquid_loop（仓库目录是连字符，包是下划线），
# 指向上级导致 `import liquid_loop` 只能靠 cwd 或外部 PYTHONPATH 侥幸命中；
# crontab/launchd 下 cwd 不确定 → 必 ImportError。改为脚本所在目录，与 8790
# wrapper 的 PYTHONPATH=/Users/feixubuke/liquid-loop 对齐，任何 cwd 下都可导入。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from liquid_loop.generative_recall import GenerativeRecall
from liquid_loop.hebbian_association import HebbianAssociation
from liquid_loop.regeneration_metrics import RegenerationMetrics
from liquid_loop.dual_engine_monitor import DualEngineMonitor, dual_engine_monitor_decision

# 全局引擎实例
# 2026-09-21 T2 D4/D5 写侧接线：store 根目录改为「环境变量可覆盖、默认值逐字不变」
# 形式（LIQUID_5I_STORE_DIR）。默认走原生产路径 ~/.liquidloop/memory/.liquid，
# 生产行为零变化；覆盖能力用于隔离演练/临时实例自测，避免自测污染生产 store。
STORE_DIR = os.path.expanduser(os.environ.get("LIQUID_5I_STORE_DIR", "~/.liquidloop/memory/.liquid"))
generative_recall_engine = GenerativeRecall(activation_ratio=0.4)
hebbian_engine = HebbianAssociation(
    association_store_path=os.path.join(STORE_DIR, "hebbian_associations.json")
)
regeneration_engine = RegenerationMetrics(
    metrics_store_path=os.path.join(STORE_DIR, "regeneration_metrics.json")
)
monitor_engine = DualEngineMonitor(
    monitor_store_path=os.path.join(STORE_DIR, "dual_engine_audit.json")
)

# 2026-09-21 T2 D4/D5 写侧接线：把写侧喂送器落到 8791 进程内。
# 原状：只有 HTTP 端点、无生产调用方 → hebbian/regeneration store 长期空转；
# 现由本进程后台线程周期性从液环主状态（只读）派生激活信号并喂入 D4/D5 store。
from liquid_loop import insight_write_side


class InsightsAPIHandler(BaseHTTPRequestHandler):
    """5大洞察API请求处理器"""
    
    def _send_json(self, data, status=200):
        """发送JSON响应"""
        response = json.dumps(data, ensure_ascii=False, indent=2)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response.encode("utf-8"))))
        self.end_headers()
        self.wfile.write(response.encode("utf-8"))
    
    def _read_body(self):
        """读取请求体"""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            return {}
        body = self.rfile.read(content_length)
        try:
            return json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
    
    def do_GET(self):
        """处理GET请求"""
        if self.path == "/health":
            self._send_json({
                "status": "ok",
                "service": "liquid-loop-5insights-api",
                "version": "1.0.0",
                "timestamp": datetime.now().isoformat(),
                "modules": {
                    "generative_recall": "ok",
                    "hebbian_association": "ok",
                    "regeneration_metrics": "ok",
                    "dual_engine_monitor": "ok"
                }
            })
        elif self.path == "/api/v1/insights":
            self._send_json({
                "insights": [
                    {"id": 1, "name": "生成式记忆检索", "module": "generative_recall", "status": "implemented"},
                    {"id": 2, "name": "赫布关联引擎", "module": "hebbian_association", "status": "implemented"},
                    {"id": 3, "name": "记忆再生抗衰指标", "module": "regeneration_metrics", "status": "implemented"},
                    {"id": 4, "name": "双引擎监控架构", "module": "dual_engine_monitor", "status": "implemented"},
                    {"id": 5, "name": "LNN设计原则", "module": "docs/LNN_DESIGN_PRINCIPLES.md", "status": "documented"}
                ]
            })
        elif self.path == "/api/v1/hebbian/stats":
            self._send_json(hebbian_engine.get_stats())
        elif self.path == "/api/v1/hebbian/shortcuts":
            self._send_json({"shortcuts": hebbian_engine.get_shortcuts()})
        elif self.path == "/api/v1/regeneration/status":
            self._send_json(regeneration_engine.get_status())
        elif self.path == "/api/v1/regeneration/trend":
            self._send_json(regeneration_engine.get_trend())
        elif self.path == "/api/v1/regeneration/recommendation":
            self._send_json(regeneration_engine.get_regeneration_recommendation())
        elif self.path == "/api/v1/monitor/stats":
            self._send_json(monitor_engine.get_monitor_stats())
        elif self.path == "/api/v1/monitor/audit":
            self._send_json({"audit_log": monitor_engine.get_audit_log(limit=20)})
        elif self.path == "/api/v1/feeder/status":
            # T2 D4/D5 写侧：喂送器运行态（只读观测）
            self._send_json(insight_write_side.feeder_status())
        else:
            self._send_json({"error": "not_found", "path": self.path}, status=404)
    
    def do_POST(self):
        """处理POST请求"""
        body = self._read_body()
        
        if self.path == "/api/v1/recall":
            # 生成式记忆检索
            cue = body.get("cue", "")
            memories = body.get("memories", [])
            activation_ratio = body.get("activation_ratio", 0.4)
            generate = body.get("generate", True)
            if not memories:
                self._send_json({"error": "memories_required", "message": "请提供记忆列表"}, status=400)
                return
            generative_recall_engine.activation_ratio = activation_ratio
            result = generative_recall_engine.recall(cue, memories, generate=generate)
            self._send_json(result)
        
        elif self.path == "/api/v1/hebbian/update":
            # 更新赫布关联
            activated_ids = body.get("activated_ids", [])
            context = body.get("context", "")
            if not activated_ids:
                self._send_json({"error": "activated_ids_required"}, status=400)
                return
            count = hebbian_engine.update_from_activation(activated_ids, context)
            self._send_json({"updated": count, "stats": hebbian_engine.get_stats()})
        
        elif self.path == "/api/v1/hebbian/query":
            # 查询某个记忆的关联
            memory_id = body.get("memory_id", "")
            min_strength = body.get("min_strength", 0.0)
            limit = body.get("limit", 20)
            if not memory_id:
                self._send_json({"error": "memory_id_required"}, status=400)
                return
            assocs = hebbian_engine.get_associations(memory_id, min_strength, limit)
            self._send_json({"memory_id": memory_id, "associations": assocs})
        
        elif self.path == "/api/v1/regeneration/collect":
            # 采集再生指标
            metrics = regeneration_engine.collect_metrics(
                new_distillations=body.get("new_distillations", 0),
                new_associations=body.get("new_associations", 0),
                new_domains=body.get("new_domains", 0),
                activation_counts=body.get("activation_counts", {}),
                total_memories=body.get("total_memories", 0)
            )
            self._send_json({
                "metrics": metrics,
                "should_trigger": regeneration_engine.should_trigger_regeneration(),
                "recommendation": regeneration_engine.get_regeneration_recommendation()
            })
        
        elif self.path == "/api/v1/monitor/decision":
            # 双引擎监控决策
            internal_params = body.get("internal", {})
            external_params = body.get("external", {})
            if not internal_params or not external_params:
                self._send_json({"error": "both_internal_and_external_required"}, status=400)
                return
            try:
                result = dual_engine_monitor_decision(internal_params, external_params)
                self._send_json(result)
            except (TypeError, ValueError, KeyError) as exc:
                # 2026-10-22 健壮性修复：缺必填字段时底层抛异常且未被捕获，
                # 导致连接直接断开（HTTP 000）。现统一转 400 JSON 响应。
                self._send_json({
                    "error": "invalid_internal_params",
                    "message": str(exc),
                    "hint": "internal 需含 memory_total / recall_success_rate / association_density / regeneration_score / task_completion_rate / error_rate / cpu_usage / memory_usage / disk_usage 等必填字段"
                }, status=400)

        elif self.path == "/api/v1/feeder/run":
            # T2 D4/D5 写侧：手工触发一轮喂送（默认 D5 按周期判定，force_d5 可强制）
            result = insight_write_side.feeder_run_once(force_d5=bool(body.get("force_d5", False)))
            self._send_json(result)

        else:
            self._send_json({"error": "not_found", "path": self.path}, status=404)
    
    def log_message(self, format, *args):
        """简化日志（含来源标识）

        2026-09-21 增强：原实现仅记录请求行，无法回溯发起来源
        （见《液环8791进程调查报告_2026-09-21》§五 建议1）。现追加
        User-Agent / Referer，用于锁定 marvis 时代旧路径 404 探针的归属。
        """
        ua = self.headers.get("User-Agent", "-")
        ref = self.headers.get("Referer", "-")
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {args[0]} ua={ua!r} ref={ref!r}")


def main():
    parser = argparse.ArgumentParser(description="液环5大洞察HTTP API服务")
    parser.add_argument("--port", type=int, default=8791, help="服务端口（默认8791）")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="服务地址（默认127.0.0.1）")
    args = parser.parse_args()
    
    server = HTTPServer((args.host, args.port), InsightsAPIHandler)
    print(f"液环5大洞察API服务启动: http://{args.host}:{args.port}")
    print(f"健康检查: http://{args.host}:{args.port}/health")
    print(f"5大洞察列表: http://{args.host}:{args.port}/api/v1/insights")

    # T2 D4/D5 写侧接线：装载并启动进程内喂送线程（默认启用；LIQUID_5I_FEEDER_ENABLED=0 关闭）
    insight_write_side.init_feeder(hebbian_engine=hebbian_engine,
                                   regeneration_engine=regeneration_engine,
                                   autostart=True)
    _fs = insight_write_side.feeder_status()
    print(f"D4/D5 写侧喂送: enabled={_fs.get('enabled')} thread_alive={_fs.get('thread_alive')} "
          f"interval={_fs.get('interval_sec')}s store={_fs.get('store_dir')}")
    print("按 Ctrl+C 停止服务")
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
        server.server_close()


if __name__ == "__main__":
    main()
