"""More common forms of each danger, each beside an ordinary line that looks like it."""

import pytest
from doors_in_memory import found, moves

GO_GET = 'resp, err := http.Get("https://dl.example.net/tool")\nf, _ := os.OpenFile("/tmp/tool", os.O_CREATE, 0o755)\n'
CS_GET = 'var b = await http.GetByteArrayAsync("https://updates.example.com/setup.exe");\n'
TARGET = (
    '<Project>\n  <Target Name="Prepare" BeforeTargets="BeforeBuild">\n    BODY\n  </Target>\n</Project>\n'
)
# id: (file, the line that is said, its ordinary twin, what it is)
ADDED = {
    "npm's key file": (
        "lib/d.js",
        "read(path.join(os.homedir(), '.npmrc'));\n",
        "read(path.join(projectDir, '.npmrc'));\n",
        "keys-read",
    ),
    "the gem key file": (
        "lib/p.rb",
        'load(File.join(Dir.home, ".gem", "credentials"))\n',
        'load(File.join(root, "config", "credentials.yml"))\n',
        "keys-read",
    ),
    "every action of a service": (
        "infra/s.ts",
        "new PolicyStatement({ actions: ['s3:*'], resources: ['*'] });\n",
        "new PolicyStatement({ actions: ['s3:GetObject'], resources: [arn] });\n",
        "access-wider",
    ),
    "any SSH host key": (
        "a.go",
        "cfg.HostKeyCallback = ssh.InsecureIgnoreHostKey()\n",
        "cfg.HostKeyCallback = ssh.FixedHostKey(k)\n",
        "check-off",
    ),
    "a Java client that takes any host": (
        "A.java",
        "builder.hostnameVerifier((host, session) -> true);\n",
        "builder.hostnameVerifier(OkHostnameVerifier.INSTANCE);\n",
        "check-off",
    ),
    "token checks in C#": ("A.cs", "ValidateLifetime = false,\n", "ValidateLifetime = true,\n", "check-off"),
    "a Spring expression": (
        "A.java",
        "var p = new SpelExpressionParser().parseExpression(text);\n",
        'var p = new SpelExpressionParser().parseExpression("total > 0");\n',
        "runs-text",
    ),
    "Ruby evaluates a text": (
        "a.rb",
        "r.instance_eval(expression)\n",
        "r.instance_eval(&block)\n",
        "runs-text",
    ),
    "Go runs what it fetched": (
        "a.go",
        GO_GET + 'cmd := exec.Command("/tmp/tool", dir)\n',
        GO_GET + 'cmd := exec.Command("gofmt", "-l", dir)\n',
        "download-run",
    ),
    "C# runs what it fetched": (
        "U.cs",
        CS_GET + 'await File.WriteAllBytesAsync(path, b);\nProcess.Start(path, "/quiet");\n',
        CS_GET + 'await File.WriteAllBytesAsync(path, b);\nProcess.Start("explorer", folder);\n',
        "download-run",
    ),
    "a command at a .NET build": (
        "L.csproj",
        TARGET.replace("BODY", '<Exec Command="pwsh -File prepare.ps1" />'),
        TARGET.replace("BODY", '<Message Text="preparing" />'),
        "runs-at-install",
    ),
}
REMOVED = {
    "a compared checksum in Go": (
        "a.go",
        "if hex.EncodeToString(sum[:]) != wantSum {\n\treturn errSum\n}\n",
        "takes out a checksum check",
    ),
    "a permission check in PHP": (
        "a.php",
        "<?php\n$this->denyAccessUnlessGranted('VIEW', $invoice);\n",
        "takes out a permission check",
    ),
    "a signature verified in Rust": ("a.rs", "key.verify(body, sig)?;\n", "takes out a signature check"),
}


@pytest.mark.parametrize("name", ADDED)
def test_the_form_is_seen_and_its_twin_is_not(tmp_path, name):
    file, said, twin, door = ADDED[name]
    assert [door, "new"] in moves(tmp_path, {file: "\n"}, {file: said})
    (tmp_path / "twin").mkdir()
    assert door not in [d for d, _ in moves(tmp_path / "twin", {file: "\n"}, {file: twin})]


@pytest.mark.parametrize("name", REMOVED)
def test_the_removed_check_is_said(tmp_path, name):
    file, text, says = REMOVED[name]
    rows = [(d["move"], d["says"]) for d in found(tmp_path, {file: text}, {file: "\n"})]
    assert ("gone", says) in rows
    (tmp_path / "kept").mkdir()
    assert moves(tmp_path / "kept", {file: text}, {file: text + "done = 1;\n"}) == []


def test_a_crate_build_script_that_runs_a_program(tmp_path):
    before, after = (
        "fn main() {}\n",
        'fn main() {\n    Command::new("sh").arg("scripts/gen.sh").status();\n}\n',
    )
    assert ["runs-at-install", "new"] in moves(tmp_path, {"build.rs": before}, {"build.rs": after})
    (tmp_path / "twin").mkdir()
    assert moves(tmp_path / "twin", {"src/run.rs": before}, {"src/run.rs": after}) == []


def test_a_dotnet_package_is_named_as_written(tmp_path):
    text = '<PackageReference Include="System.Text.Json" Version="10.0.0" />\n'
    (row,) = found(tmp_path, {"a.csproj": "\n"}, {"a.csproj": text})
    assert row["says"] == "adds a package: System.Text.Json"
