"""Isolated 32-bit bridge. Only Rosette's validated data reaches this process."""
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET


def check_pins(xml, parts):
    """Read the saved MS14, including on releases without ReportNetlist."""
    tree = ET.parse(xml)
    def items(kind):
        return {i.get("CiID"): i.find(kind) for i in tree.iter("Item")
                if i.get("Class") == kind and i.find(kind) is not None}
    def name(obj):
        return obj.get("LocalName", "").removeprefix("&ASC").casefold()
    components, nodes = items("CiComponent"), items("CiNode")
    actual = {}
    for key, pin in items("CiPort").items():
        ref = name(components[pin.get("Component")])
        if ref == "0":
            continue
        ends = pin.findall("Nodes/Item")
        if len(ends) != 1:
            raise ValueError(f"{ref} 引脚 {name(pin)} 未接入唯一网络")
        net = nodes[ends[0].get("CiID")]
        if key not in {port.get("CiID") for port in net.findall("Ports/Item")}:
            raise ValueError(f"{ref} 引脚与网络记录不一致")
        pair = ref, name(pin)
        if pair in actual:
            raise ValueError(f"{ref} 引脚编号重复")
        actual[pair] = name(net)
    expected = {(row[0].casefold(), str(i)): value.casefold()
                for row in parts for i, value in enumerate(row[1:3], 1)}
    if actual != expected:
        mismatch = next((f"{r}.{i} 应接 {node}，实际为 {actual.get((r,i),'缺失')}"
                         for (r,i), node in expected.items() if actual.get((r,i)) != node), "存在多余引脚")
        raise ValueError("原理图连线与网表不符 · " + mismatch)
    return len(actual)


def stage(label):
    print(json.dumps({"stage": label}), flush=True)


def layout(parts):
    """Give a simple source, series resistor and grounded load separate branches."""
    if len(parts) != 3:
        return {}
    sources = [p for p in parts if p[0][0] == "V" and p[2] == "0"]
    series = [p for p in parts if p[0][0] == "R" and "0" not in p[1:3]]
    loads = [p for p in parts if p[0][0] == "R" and p[2] == "0"]
    if not (sources and series and loads and series[0][1:3] == [sources[0][1], loads[0][1]]):
        return {}
    return dict(component_positions={sources[0][0]:[99,216],series[0][0]:[252,99],
                                     loads[0][0]:[504,216],"0":[99,414]},
                component_orientations={loads[0][0]:"vertical"})


def run(request, folder):
    from multisim_mcp import server
    status = server.runtime_status()
    if not status.get("runtime_compatible") or status.get("experiment_backend", {}).get("selected") != "multisim":
        raise RuntimeError("请检查 32 位 Multisim 自动化环境")
    body = request["body"]
    parts = [line.split() for line in body.splitlines() if not line.startswith(("*", "."))]
    server.circuit_design_from_spice(body, title="Rosette")
    stage("连接本机 Multisim")
    app = server.connect()
    try:
        if not app["connected"] or Path(app["path"]).resolve() != Path(request["exe"]).resolve():
            raise RuntimeError("系统注册的 Multisim 与所选程序不一致，请核对程序位置")
        # Multisim 14.0 can refuse further automation after ReportNetlist.
        # Run the source simulation on our own blank document before opening MS14.
        server.new_circuit()
        stage("运行仿真并读取采样数据")
        try:
            data = server.run_spice_netlist(body, request["command"], str(folder),
                                            timeout=60, backend="multisim")
        finally:
            server.stop_simulation()
        if (not data.get("success") or data.get("timed_out") or not data.get("safe_commands")
                or not data.get("n_points") or data.get("last_error")):
            raise RuntimeError("Multisim 未返回有效数据 · " + str(data.get("last_error") or data.get("log_tail", ""))[-240:])
        stage("生成可编辑原理图并在 Multisim 中回读")
        design = folder / "circuit.ms14"
        # Explicit reopen + enumeration + decoded pin check below avoid the
        # ReportNetlist call that breaks subsequent COM calls in 14.0.
        result = server.create_schematic_from_netlist(body, str(design), verify=False, open_after_build=False,
                                                     require_layout_pass=True, **layout(parts))
        if not result.get("success"):
            raise ValueError("原理图布局未通过，请检查电路规模和节点连接")
        opened = server.open_circuit(str(design))
        if Path(opened.get("file","")).resolve() != design.resolve():
            raise RuntimeError("Multisim 没有打开本轮原理图")
        found = {k.casefold() for k in server.enum_components()["components"]}
        if found != {row[0].casefold() for row in parts}:
            raise ValueError("原理图布局或元件回读未通过，请检查元件、节点和电路规模")
        stage("从保存的工程逐脚核对连接")
        decoded = folder / "roundtrip.xml"
        server.decode_ms14(str(design), str(decoded))
        pins = check_pins(decoded, parts)
        stage("导出原理图预览")
        preview = folder / "schematic.png"
        try:
            server.get_circuit_image(str(preview))
        except Exception:
            preview.unlink(missing_ok=True)
        return dict(version=app["version"], count=data["n_points"], pins=pins, preview=preview.is_file())
    finally:
        # Closing this bridge releases only the connection it acquired.
        # A global Disconnect would also tear down a pre-existing session.
        server._MULTISIM_WORKER.close()


if __name__ == "__main__":
    try:
        response = run(json.load(sys.stdin), Path.cwd())
    except Exception as exc:
        response = dict(error=str(exc)[:420] or type(exc).__name__, design=isinstance(exc, ValueError))
    print(json.dumps({"result": response}), flush=True)
