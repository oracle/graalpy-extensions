# Copyright (c) 2023, 2025, Oracle and/or its affiliates. All rights reserved.
# DO NOT ALTER OR REMOVE COPYRIGHT NOTICES OR THIS FILE HEADER.
#
# The Universal Permissive License (UPL), Version 1.0
#
# Subject to the condition set forth below, permission is hereby granted to any
# person obtaining a copy of this software, associated documentation and/or
# data (collectively the "Software"), free of charge and under any and all
# copyright rights in the Software, and any and all patent rights owned or
# freely licensable by each licensor hereunder covering either (i) the
# unmodified Software as contributed to or provided by such licensor, or (ii)
# the Larger Works (as defined below), to deal in both
#
# (a) the Software, and
#
# (b) any piece of software and/or hardware listed in the lrgrwrks.txt file if
# one is included with the Software each a "Larger Work" to which the Software
# is contributed by such licensors),
#
# without restriction, including without limitation the rights to copy, create
# derivative works of, display, perform, and distribute the Software and make,
# use, sell, offer for sale, import, export, have made, and have sold the
# Software and the Larger Work(s), and to sublicense the foregoing rights on
# either these or other terms.
#
# This license is subject to the following condition:
#
# The above copyright notice and either this complete permission notice or at a
# minimum a reference to the UPL must be included in all copies or substantial
# portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import os
import pathlib
import re
import glob
import shutil
import sys
import textwrap
import xml.sax.saxutils

import util
from util import TemporaryTestDirectory, Logger, long_running_test, native_image_all

MISSING_FILE_WARNING = "The list of installed Python packages does not match the packages specified in the graalpy-maven-plugin configuration."
PACKAGES_CHANGED_ERROR = "but packages and their version constraints in graalpy-maven-plugin configuration are different then previously used to generate the lock file"
VENV_UPTODATE = "Virtual environment is up to date with lock file, skipping install"

class MavenPluginTest(util.BuildToolTestBase):
    @classmethod
    def _install_artifact_from_local_repo(cls, base_path, custom_repo, artifact_id, log):
        jar_dir = os.path.join(
            base_path,
            cls.archetypeGroupId.replace(".", os.path.sep),
            artifact_id,
            util.graalvmVersion,
        )
        # For SNAPSHOT versions, search for timestamped jars using the base version (without '-SNAPSHOT')
        is_snapshot = util.graalvmVersion.endswith("-SNAPSHOT")
        base_version = util.graalvmVersion[:-9] if is_snapshot else util.graalvmVersion

        if is_snapshot:
            # Only match timestamped SNAPSHOT artifacts without classifiers (e.g., exclude '-sources', '-javadoc', etc.)
            # Expected JAR basename: {artifactId}-{baseVersion}-{yyyyMMdd}.{HHmmss}-{buildNumber}.jar
            # Example: graalpy-archetype-polyglot-app-25.1.0-20251201.162741-1.jar
            jar_glob = os.path.join(jar_dir, f"{artifact_id}-{base_version}-*.jar")
            all_candidates = glob.glob(jar_glob)
            pattern = re.compile(rf"^{re.escape(artifact_id)}-{re.escape(base_version)}(?P<suffix>-\d{{8}}\.\d{{6}}-\d+)\.jar$")
            jar_candidates = [p for p in all_candidates if pattern.match(os.path.basename(p))]
            if not jar_candidates:
                log.append(f"'{custom_repo}': no timestamped SNAPSHOT jars matching pattern {pattern.pattern} in: {jar_glob}")
                return False
            jar = max(jar_candidates, key=os.path.getmtime)

            jar_base = os.path.basename(jar)
            m = pattern.match(jar_base)
            suffix = m.group("suffix") if m else ""
            pom = os.path.join(jar_dir, f"{artifact_id}-{base_version}{suffix}.pom")
        else:
            jar = os.path.join(jar_dir, f"{artifact_id}-{util.graalvmVersion}.jar")
            if not os.path.exists(jar):
                log.append(f"'{custom_repo}': could not find: {jar}")
                return False
            pom = os.path.join(jar_dir, f"{artifact_id}-{util.graalvmVersion}.pom")
            jar_base = os.path.basename(jar)

        if not os.path.exists(pom):
            log.append(f"'{custom_repo}': POM with matching suffix not found for jar {jar_base}")
            return False

        cmd = [
            "mvn",
            "install:install-file",
            f"-Dfile={jar}",
            f"-DgroupId={cls.archetypeGroupId}",
            f"-DartifactId={artifact_id}",
            f"-Dversion={util.graalvmVersion}",
            "-Dpackaging=jar",
            f"-DpomFile={pom}",
            "-DcreateChecksum=true",
        ]
        out, return_code = util.run_cmd(cmd, env=cls.env)
        assert return_code == 0, out
        return True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.archetypeGroupId = "org.graalvm.python"
        cls.archetypeArtifactId = "graalpy-archetype-polyglot-app"

    @classmethod
    def _write_archetype_driver_pom(cls, tmpdir):
        repositories = []
        plugin_repositories = []
        for idx, repo in enumerate(util.extra_maven_repos):
            repo_id = f"extra-maven-repo-{idx}"
            repo_url = xml.sax.saxutils.escape(repo)
            repositories.append(textwrap.dedent(f"""\
                <repository>
                  <id>{repo_id}</id>
                  <url>{repo_url}</url>
                  <releases>
                    <enabled>true</enabled>
                  </releases>
                  <snapshots>
                    <enabled>true</enabled>
                  </snapshots>
                </repository>"""))
            plugin_repositories.append(textwrap.dedent(f"""\
                <pluginRepository>
                  <id>{repo_id}</id>
                  <url>{repo_url}</url>
                  <releases>
                    <enabled>true</enabled>
                  </releases>
                  <snapshots>
                    <enabled>true</enabled>
                  </snapshots>
                </pluginRepository>"""))

        repositories_xml = textwrap.indent("\n".join(repositories), "    ")
        plugin_repositories_xml = textwrap.indent("\n".join(plugin_repositories), "    ")
        pom = os.path.join(str(tmpdir), "graalpy-archetype-driver-pom.xml")
        lines = [
            '<project xmlns="http://maven.apache.org/POM/4.0.0"',
            '         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
            '         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">',
            "  <modelVersion>4.0.0</modelVersion>",
            "  <groupId>archetype.it</groupId>",
            "  <artifactId>graalpy-archetype-driver</artifactId>",
            "  <version>1.0-SNAPSHOT</version>",
        ]
        if repositories:
            lines += [
                "  <repositories>",
                repositories_xml,
                "  </repositories>",
                "  <pluginRepositories>",
                plugin_repositories_xml,
                "  </pluginRepositories>",
            ]
        lines.append("</project>")
        with open(pom, "w") as f:
            f.write("\n".join(lines) + "\n")
        return pom

    def generate_app(self, tmpdir, target_dir, target_name, pom_template=None, group_id="archetype.it", package="it.pkg", log=Logger()):
        driver_pom = self._write_archetype_driver_pom(tmpdir)
        cmd = util.GLOBAL_MVN_CMD + [
            "-U",
            "-f",
            driver_pom,
            "org.apache.maven.plugins:maven-archetype-plugin:3.4.1:generate",
            "-B",
            "-DarchetypeCatalog=internal",
            f"-DarchetypeGroupId={self.archetypeGroupId}",
            f"-DarchetypeArtifactId={self.archetypeArtifactId}",
            f"-DarchetypeVersion={self.graalvmVersion}",
            f"-DartifactId={target_name}",
            f"-DgroupId={group_id}",
            f"-Dpackage={package}",
            "-Dversion=0.1-SNAPSHOT",
            f"-DoutputDirectory={tmpdir}",
        ]
        out, return_code = util.run_cmd(cmd, self.env, cwd=str(tmpdir), logger=log)
        util.check_ouput("BUILD SUCCESS", out, logger=log)

        if pom_template:
            shutil.copyfile(pom_template, os.path.join(target_dir, "pom.xml"))

        util.patch_pom_repositories(os.path.join(target_dir, "pom.xml"))

        mvnw_dir = os.path.join(os.path.dirname(__file__), "mvnw")
        shutil.copy(os.path.join(mvnw_dir, "mvnw"), os.path.join(target_dir, "mvnw"))
        shutil.copy(os.path.join(mvnw_dir, "mvnw.cmd"), os.path.join(target_dir, "mvnw.cmd"))
        shutil.copytree(os.path.join(mvnw_dir, ".mvn"), os.path.join(target_dir, ".mvn"))

        meta_inf_native_image_dir = os.path.join(target_dir, "src", "main", "resources", "META-INF", "native-image")
        os.makedirs(meta_inf_native_image_dir, exist_ok=True)
        shutil.copy(os.path.join(os.path.dirname(__file__), "native-image.properties"), os.path.join(meta_inf_native_image_dir, "native-image.properties"))

    def check_generated_app(self, use_default_vfs_path):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "generated_app_test"
            if use_default_vfs_path:
                target_name += "_default_vfs_path"

            log = Logger()
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name, log=log)

            vfs_prefix = os.path.join('GRAALPY-VFS', 'archetype.it', target_name)
            graalpy_main_src = os.path.join(target_dir, "src", "main", "java", "it", "pkg", "GraalPy.java")
            if use_default_vfs_path:
                util.replace_in_file(os.path.join(target_dir, "pom.xml"),
                                     "<resourceDirectory>GRAALPY-VFS/${project.groupId}/${project.artifactId}</resourceDirectory>", "")
                util.replace_in_file(graalpy_main_src,
                                    '.resourceDirectory("GRAALPY-VFS/archetype.it/generated_app_test_default_vfs_path")', "")
                resources_dir = os.path.join(target_dir, 'src', 'main', 'resources')
                shutil.move(os.path.join(resources_dir, vfs_prefix), os.path.join(resources_dir, util.DEFAULT_VFS_PREFIX))
                vfs_prefix = util.DEFAULT_VFS_PREFIX

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            native_image_arg = []
            if util.native_image_smoke():
                native_image_arg = ['-Pnative']

            # build
            cmd = mvnw_cmd + ["package"] + native_image_arg + ["-DmainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)
            util.check_ouput("Virtual filesystem is deployed to default resources directory", out, contains=use_default_vfs_path, logger=log)
            util.check_ouput("This can cause conflicts if used with other Java libraries that also deploy GraalPy virtual filesystem.", out, contains=use_default_vfs_path, logger=log)

            target_vfs = os.path.join(target_dir, "target", "classes", vfs_prefix)

            # check fileslist.txt
            fl_path = os.path.join(target_vfs, "fileslist.txt")
            with open(fl_path) as f:
                lines = f.readlines()
            vfs_prefix_in_res = vfs_prefix.replace("\\", "/")
            assert "/" + vfs_prefix_in_res + "/\n" in lines, "'/" + vfs_prefix_in_res + "/' not found in: \n\n" + ''.join(lines) + log

            # Check that python files got compiled with hash-based verification
            util.check_pyc_files(os.path.join(target_dir, "src"), target_vfs)

            # Execute and check in JVM mode
            cmd = mvnw_cmd + ["exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("hello java", out, logger=log)

            if util.native_image_smoke():
                # execute and check native image
                cmd = [os.path.join(target_dir, "target", target_name)]
                out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
                util.check_ouput("hello java", out, logger=log)

            # 2.) check java build and exec
            # run with java asserts on
            if self.env.get("MAVEN_OPTS"):
                self.env["MAVEN_OPTS"] = self.env.get("MAVEN_OPTS") + " -ea -esa"
            else:
                self.env["MAVEN_OPTS"] = "-ea -esa"

            # import struct from python file triggers extract of native extension files in VirtualFileSystem
            hello_src = os.path.join(target_dir, "src", "main", "resources", vfs_prefix, "src", "hello.py")
            with open(hello_src) as f:
                contents = f.read()
            with open(hello_src, 'w') as f:
                f.write("import struct\n" + contents)

            # rebuild and exec
            cmd = mvnw_cmd + ["package", "exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)
            util.check_ouput("hello java", out, logger=log)

            #GR-51132 - NoClassDefFoundError when running polyglot app in java mode
            util.check_ouput("java.lang.NoClassDefFoundError", out, False, logger=log)

            # move app to another folder
            # this will break launcher symlinks, but should be able to recover from that
            target_dir2 = os.path.join(str(tmpdir), target_name + ".2")
            os.rename(target_dir, target_dir2)
            mvnw_cmd2 = util.get_mvn_wrapper(target_dir2, self.env)
            # adding new dep triggers launcher without venv regen
            util.replace_in_file(os.path.join(target_dir2, "pom.xml"), "<packages>", "<packages>\n<package>ujson==6.1.0</package>\n")
            cmd = mvnw_cmd2 + ["package", "exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir2, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)
            util.check_ouput("Deleting GraalPy venv due to changed launcher path", out, logger=log)
            util.check_ouput("hello java", out, logger=log)
            util.check_ouput("not compatible with the current platform", out, contains=False, logger=log)

            # create fake native files and patch contents file in venv
            # to trigger native extension built on different platform warning
            venv_dir = os.path.join(target_dir2, "target", "classes", "org.graalvm.python.vfs" if use_default_vfs_path else vfs_prefix, "venv")
            for suffix in [".so", ".dylib", ".dll"]:
                with open(os.path.join(venv_dir, "nativefile" + suffix), "w") as file:
                    file.write("test")
            cmd = mvnw_cmd2 + ["package"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir2, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)

            util.replace_in_file(os.path.join(venv_dir, "contents"), "platform=", "platform=test")
            cmd = mvnw_cmd2 + ["exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir2, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)
            util.check_ouput("hello java", out, logger=log)
            util.check_ouput("not compatible with the current platform", out, logger=log)


    @util.skip_on_windows("ujson installation broken on Windows")
    def test_generated_app_vanilla(self):
        self.check_generated_app(use_default_vfs_path=False)


    @long_running_test
    def test_generated_app_with_default_vfs_path(self):
        self.check_generated_app(use_default_vfs_path=True)


    def test_lock_file(self):
        with util.TemporaryTestDirectory() as tmpdir:

            target_name = "test_lock_file"
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name)

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)
            # run with java asserts on
            if self.env.get("MAVEN_OPTS"):
                self.env["MAVEN_OPTS"] = self.env.get("MAVEN_OPTS") + " -ea -esa"
            else:
                self.env["MAVEN_OPTS"] = "-ea -esa"

            # start with requests package without version
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "termcolor==2.2", "requests")

            # build
            cmd = mvnw_cmd + ["package", "-DgraalPyLockFile=test-graalpy.lock"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("pip install", out)
            util.check_ouput("BUILD SUCCESS", out)
            util.check_ouput(MISSING_FILE_WARNING, out, contains=True)
            assert not os.path.exists(os.path.join(target_dir, "test-graalpy.lock"))

            # freeze without version
            cmd = mvnw_cmd + ["org.graalvm.python:graalpy-maven-plugin:lock-packages", "-DgraalPyLockFile=test-graalpy.lock"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out, contains=True)
            util.check_ouput(MISSING_FILE_WARNING, out, contains=False)
            assert os.path.exists(os.path.join(target_dir, "test-graalpy.lock"))
            os.remove(os.path.join(target_dir, "test-graalpy.lock"))

            # freeze with correct version. urllib3 2.7 requires
            # ssl.VERIFY_X509_PARTIAL_CHAIN, which is not available with
            # GraalPy's JSSE-backed ssl module.
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "requests", "requests==2.32.3")
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "</packages>", "<package>urllib3&gt;=1.26,&lt;2.7</package>\n</packages>")
            cmd = mvnw_cmd + ["org.graalvm.python:graalpy-maven-plugin:lock-packages", "-DgraalPyLockFile=test-graalpy.lock"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out, contains=True)
            util.check_ouput(MISSING_FILE_WARNING, out, contains=False)
            assert os.path.exists(os.path.join(target_dir, "test-graalpy.lock"))

            # add termcolor and build - fails as it is not part of lock file
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "</packages>", "<package>termcolor==2.2</package>\n</packages>")
            cmd = mvnw_cmd + ["package", "-DgraalPyLockFile=test-graalpy.lock"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out, contains=False)
            util.check_ouput(PACKAGES_CHANGED_ERROR, out)
            util.check_ouput(MISSING_FILE_WARNING, out, contains=False)
            assert os.path.exists(os.path.join(target_dir, "test-graalpy.lock"))

            # freeze with termcolor
            # stop using lock file system property but test also with field in pom.xml
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "</packages>", "</packages>\n<graalPyLockFile>test-graalpy.lock</graalPyLockFile>")
            cmd = mvnw_cmd + ["org.graalvm.python:graalpy-maven-plugin:lock-packages"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out, contains=True)
            util.check_ouput(MISSING_FILE_WARNING, out, contains=False)
            assert os.path.exists(os.path.join(target_dir, "test-graalpy.lock"))

            # should be able to import requests if installed
            util.replace_in_file(os.path.join(target_dir, "src", "main", "java", "it", "pkg", "GraalPy.java"),
                                 "import hello",
                                 "import requests; import hello")

            # rebuild with lock file and exec
            cmd = mvnw_cmd + ["package", "exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)
            util.check_ouput(VENV_UPTODATE, out)
            util.check_ouput("hello java", out)
            util.check_ouput(MISSING_FILE_WARNING, out, contains=False)

            # disable packages config in pom - run with no packages, only lock file
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "<packages>", "<!--<packages>")
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "</packages>", "</packages>-->")

            # clean and rebuild fails
            cmd = mvnw_cmd + ["clean", "package"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out, contains=False)
            util.check_ouput(MISSING_FILE_WARNING, out, contains=False)


    def test_generated_app_external_resources(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "generated_app_ext_resources_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name)

            # patch project to use external directory for resources
            resources_dir = os.path.join(target_dir, "python-resources")
            os.makedirs(resources_dir, exist_ok=True)
            src_dir = os.path.join(resources_dir, "src")
            os.makedirs(src_dir, exist_ok=True)
            # copy hello.py
            gen_vfs_prefix = os.path.join('GRAALPY-VFS', 'archetype.it', target_name)
            shutil.copyfile(os.path.join(target_dir, "src", "main", "resources", gen_vfs_prefix, "src", "hello.py"), os.path.join(src_dir, "hello.py"))
            shutil.rmtree(os.path.join(target_dir, "src", "main", "resources", gen_vfs_prefix))
            # patch GraalPy.java
            util.replace_in_file(os.path.join(target_dir, "src", "main", "java", "it", "pkg", "GraalPy.java"),
                "package it.pkg;",
                "package it.pkg;\nimport java.nio.file.Path;")
            util.replace_in_file(os.path.join(target_dir, "src", "main", "java", "it", "pkg", "GraalPy.java"),
                 f'VirtualFileSystem vfs = VirtualFileSystem.newBuilder().resourceDirectory("GRAALPY-VFS/archetype.it/{target_name}").build();', "")
            util.replace_in_file(os.path.join(target_dir, "src", "main", "java", "it", "pkg", "GraalPy.java"),
                "GraalPyResources.forVirtualFileSystem(vfs)",
                "GraalPyResources.forExternalDirectory(Path.of(\"" + (resources_dir if "win32" != sys.platform else resources_dir.replace("\\", "\\\\")) + "\"))")

            # patch pom.xml
            util.replace_in_file(os.path.join(target_dir, "pom.xml"),
                "<packages>",
                "<externalDirectory>${project.basedir}/python-resources</externalDirectory>\n<packages>")

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            native_image_arg = []
            if util.native_image_all():
                native_image_arg = ['-Pnative']

            # build
            cmd = mvnw_cmd + ["package"] + native_image_arg + ["-DmainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)

            # execute and check JVM mode
            cmd = mvnw_cmd + ["exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("hello java", out)

            if util.native_image_all():
                # execute and check native image
                cmd = [os.path.join(target_dir, "target", target_name)]
                out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
                util.check_ouput("hello java", out)

            # 2.) check java build and exec
            # run with java asserts on
            if self.env.get("MAVEN_OPTS"):
                self.env["MAVEN_OPTS"] = self.env.get("MAVEN_OPTS") + " -ea -esa"
            else:
                self.env["MAVEN_OPTS"] = "-ea -esa"

            # build and exec
            cmd = mvnw_cmd + ["package", "exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)
            util.check_ouput("hello java", out)


    def test_fail_without_graalpy_dep(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "fail_without_graalpy_dep_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            pom_template = os.path.join(os.path.dirname(__file__), "fail_without_graalpy_dep_pom.xml")
            self.generate_app(tmpdir, target_dir, target_name, pom_template)

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            cmd = mvnw_cmd + ["process-resources"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("Missing GraalPy dependency. Please add to your pom either org.graalvm.polyglot:python-community or org.graalvm.polyglot:python", out)


    def test_check_home_warning(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "check_home_warning_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            pom_template = os.path.join(os.path.dirname(__file__), "check_home_pom.xml")
            self.generate_app(tmpdir, target_dir, target_name, pom_template)

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            # 1. process-resources with no pythonHome config - no warning printed
            process_resources_cmd = mvnw_cmd + ["process-resources"]
            out, return_code = util.run_cmd(process_resources_cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)
            util.check_ouput("the python language home is always available", out, contains=False)

            # 2. process-resources with pythonHome - warning printed
            shutil.copyfile(pom_template, os.path.join(target_dir, "pom.xml"))
            util.patch_pom_repositories(os.path.join(target_dir, "pom.xml"))
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "</configuration>", "<pythonHome></pythonHome></configuration>")
            out, return_code = util.run_cmd(process_resources_cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)
            util.check_ouput("the python language home is always available", out, contains=True)

    @long_running_test
    def test_check_home(self):
        if not util.native_image_all():
            self.skipTest("native-image tests disabled")
        with TemporaryTestDirectory() as tmpdir:
            target_name = "check_home_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name)

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            # 1. native image with include all
            log = Logger()
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "<fallback>false</fallback>",
                                 textwrap.dedent("""<systemProperties>
                                    <org.graalvm.python.resources.include>.*</org.graalvm.python.resources.include>
                                    <org.graalvm.python.resources.log>true</org.graalvm.python.resources.log>
                                 </systemProperties>
                                 <fallback>false</fallback>"""))

            cmd = mvnw_cmd + ["package", "-Pnative"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out)

            cmd = [os.path.join(target_dir, "target", target_name)]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("hello java", out, logger=log)

            # 2. native image with bogus include -> nothing included, graalpy won't even start
            log = Logger()
            bogus_include = "<org.graalvm.python.resources.include>bogus-include</org.graalvm.python.resources.include>"
            util.replace_in_file(os.path.join(target_dir, "pom.xml"),
                                 "<org.graalvm.python.resources.include>.*</org.graalvm.python.resources.include>",
                                 bogus_include)

            cmd = mvnw_cmd + ["package", "-Pnative"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out)

            cmd = [os.path.join(target_dir, "target", target_name)]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("could not determine Graal.Python's core path", out, logger=log)

            # 3. native image with excluded email package -> graalpy starts but no module named 'email'
            log = Logger()
            util.replace_in_file(os.path.join(target_dir, "pom.xml"), bogus_include,
                textwrap.dedent(f"""<org.graalvm.python.resources.include>.*</org.graalvm.python.resources.include>
                                    <org.graalvm.python.resources.exclude>.*/email/.*</org.graalvm.python.resources.exclude>
                                    <org.graalvm.python.resources.log>true</org.graalvm.python.resources.log>"""))
            util.replace_in_file(os.path.join(target_dir, "src", "main", "java", "it", "pkg", "GraalPy.java"),
                "import hello",
                "import email; import hello")

            cmd = mvnw_cmd + ["package", "-Pnative"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out)

            cmd = [os.path.join(target_dir, "target", target_name)]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir, logger=log)
            util.check_ouput("No module named 'email'", out, logger=log)


    def test_empty_packages(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "empty_packages_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            pom_template = os.path.join(os.path.dirname(__file__), "check_packages_pom.xml")
            self.generate_app(tmpdir, target_dir, target_name, pom_template)

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            cmd = mvnw_cmd + ["process-resources"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)

            cmd = mvnw_cmd + ["-X", "org.graalvm.python:graalpy-maven-plugin:lock-packages"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out, contains=False)
            util.check_ouput("In order to run the lock-packages goal there have to be python packages declared in the graalpy-maven-plugin configuration", out)
            assert not os.path.exists(os.path.join(target_dir, "graalpy.lock"))

            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "</packages>", "<package></package><package> </package></packages>")

            cmd = mvnw_cmd + ["process-resources"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)

            cmd = mvnw_cmd + ["org.graalvm.python:graalpy-maven-plugin:lock-packages"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out, contains=False)
            util.check_ouput("In order to run the lock-packages goal there have to be python packages declared in the graalpy-maven-plugin configuration", out)
            assert not os.path.exists(os.path.join(target_dir, "graalpy.lock"))


    def test_python_resources_dir_deprecation(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "python_res_dir_deprecation_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name)

            resources_dir = os.path.join(target_dir, "python-resources")
            os.makedirs(resources_dir, exist_ok=True)

            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "org.graalvm.polyglot", "org.graalvm.python")

            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "<packages>",
                                 "<pythonResourcesDirectory>${project.basedir}/python-resources</pythonResourcesDirectory>"
                                 "<packages>")

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            cmd = mvnw_cmd + ["package"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            assert return_code == 0
            util.check_ouput("Option <pythonResourcesDirectory> is deprecated and will be removed. Use <externalDirectory> instead", out)
            util.check_ouput("BUILD SUCCESS", out)
            assert os.path.exists(os.path.join(resources_dir, 'venv'))



    def test_python_resources_dir_and_external_dir_error(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "python_res_dir_deprecation_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name)

            resources_dir = os.path.join(target_dir, "python-resources")
            os.makedirs(resources_dir, exist_ok=True)

            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "org.graalvm.polyglot", "org.graalvm.python")

            util.replace_in_file(os.path.join(target_dir, "pom.xml"), "<packages>",
                                 "<pythonResourcesDirectory>${project.basedir}/python-resources</pythonResourcesDirectory>"
                                 "<externalDirectory>${project.basedir}/python-resources</externalDirectory>"
                                 "<packages>")

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            cmd = mvnw_cmd + ["package"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
            assert return_code != 0
            util.check_ouput("Cannot use <externalDirectory> and <resourceDirectory> at the same time", out)



    def test_java_home_change(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "check_home_warning_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name)

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

            # build the app
            process_resources_cmd = mvnw_cmd + ["package"]
            out, return_code = util.run_cmd(process_resources_cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)

            # update the generated launcher, so that it looks like it's been generated with different Java path
            pyenvcfg = os.path.join(target_dir, 'target', 'pyvenv.cfg')
            if os.path.exists(pyenvcfg):
                util.replace_in_file(pyenvcfg, os.environ['JAVA_HOME'], '/bogus/java/home')
            else:
                util.replace_in_file(os.path.join(target_dir, 'target', 'graalpy.sh'), os.environ['JAVA_HOME'], '/bogus/java/home')

            util.replace_in_file(os.path.join(target_dir, 'pom.xml'), 'termcolor==2.2', 'termcolor==2')
            process_resources_cmd = mvnw_cmd + ["package"]
            out, return_code = util.run_cmd(process_resources_cmd, self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)


    # Creates two Java apps from given pom templates, the dependencies between them
    # must be configured in the pom template(s)
    def _prepare_multi_project(self, tmpdir, app1_pom_template_name, app2_pom_template_name):
        app1_dir = os.path.join(str(tmpdir), "app1")
        pom_template = os.path.join(os.path.dirname(__file__), app1_pom_template_name)
        self.generate_app(tmpdir, app1_dir, "app1", pom_template, group_id="org.graalvm.python.tests", package="app1")

        app2_dir = os.path.join(str(tmpdir), "app2")
        pom_template = os.path.join(os.path.dirname(__file__), app2_pom_template_name)
        self.generate_app(tmpdir, app2_dir, "app2", pom_template, group_id="org.graalvm.python.tests", package="app2")

        app1_mvnw_cmd = util.get_mvn_wrapper(app1_dir, self.env)
        app2_mvnw_cmd = util.get_mvn_wrapper(app2_dir, self.env)

        for (app_dir, pkg) in [(app1_dir, "app1"), (app2_dir, "app2")]:
            graalpy_main_src = os.path.join(app_dir, "src", "main", "java", pkg, "GraalPy.java")
            util.replace_in_file(graalpy_main_src,
                         f'.resourceDirectory("GRAALPY-VFS/org.graalvm.python.tests/{pkg}")', "")
            vfs_prefix = os.path.join('GRAALPY-VFS', 'org.graalvm.python.tests', pkg)
            resources_dir = os.path.join(app_dir, 'src', 'main', 'resources')
            shutil.move(os.path.join(resources_dir, vfs_prefix), os.path.join(resources_dir, util.DEFAULT_VFS_PREFIX))

        return app1_dir, app1_mvnw_cmd, app2_dir, app2_mvnw_cmd

    @long_running_test
    @util.skip_on_windows("ujson installation broken on Windows")
    def test_multiple_merged_vfs(self):
        if not util.native_image_all():
            self.skipTest("native-image tests disabled")
        with util.TemporaryTestDirectory() as tmpdir:
            # Setup: app2 depends on app1
            #        app1 depends on termcolor and in it user script hello.py it calls termcolor
            #        app2 depends on ujson, calls app1's hello script and ujson directly
            app1_dir, app1_mvnw_cmd, app2_dir, app2_mvnw_cmd = \
                self._prepare_multi_project(tmpdir,
                                            "prepare_venv_termcolor_pom.xml",
                                            "merged_vfs_ujson_pom.xml")

            out, return_code = util.run_cmd(app1_mvnw_cmd + ['package', 'install'], self.env, cwd=app1_dir)
            util.check_ouput("BUILD SUCCESS", out)

            out, return_code = util.run_cmd(app2_mvnw_cmd + ['package'], self.env, cwd=app2_dir)
            util.check_ouput("BUILD SUCCESS", out)

            # Using app2 "as is" gives error
            cmd = app2_mvnw_cmd + ["package", "exec:java", "-Dexec.mainClass=app2.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir)
            util.check_ouput("Found multiple embedded virtual filesystem instances", out)
            assert return_code != 0

            app1_jar_url_regex = re.compile(r"jar:file:.*/org/graalvm/python/tests/app1/1\.0-SNAPSHOT/app1-1\.0-SNAPSHOT\.jar!/")
            found = app1_jar_url_regex.findall(out)
            if not found:
                raise AssertionError(f"Cannot find app1 URL in the output")
            app1_jar_url = found.pop()

            # Allow multiple VFS => error: duplicate entries
            cmd = app2_mvnw_cmd + ["-Dorg.graalvm.python.vfs.allow_multiple=true", "clean", "package", "exec:java", "-Dexec.mainClass=app2.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir)
            util.check_ouput("There are duplicate entries", out)
            assert return_code != 0

            # Select app1 VFS => works
            cmd = app2_mvnw_cmd + [f"-Dorg.graalvm.python.vfs.root_url={app1_jar_url}",
                                   "clean", "package", "exec:java", "-Dexec.mainClass=app2.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir)
            util.check_ouput("hello java", out)
            assert return_code == 0

            # Select app2 VFS => termcolor not found
            app2_uri = pathlib.Path(app2_dir).resolve().as_uri()
            app2_uri = app2_uri[len("file://"):]
            if not app2_uri.endswith('/'):
                app2_uri += '/'
            cmd = app2_mvnw_cmd + [f"-Dorg.graalvm.python.vfs.root_url=file:{app2_uri}target/classes/org.graalvm.python.vfs/",
                                   "clean", "package", "exec:java", "-Dexec.mainClass=app2.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir)
            util.check_ouput("No module named 'termcolor'", out)
            assert return_code != 0

            # Remove hello.py from app2 => now it should all work
            # The app calls termcolor (from app1 package), also add call to ujson (from app2 package)
            os.remove(os.path.join(app2_dir, "src", "main", "resources", "org.graalvm.python.vfs", "src", "hello.py"))
            util.replace_in_file(os.path.join(app2_dir, "src", "main", "java", "app2", "GraalPy.java"),
                                 'hello.hello("java");',
                                 '''
                                 hello.hello("java");
                                 context.eval("python", "import ujson; print(ujson.dumps([{'key': 'value'}, 81, True]))");
                                 ''')

            cmd = app2_mvnw_cmd + ["-Dorg.graalvm.python.vfs.allow_multiple=true", "clean", "package", "exec:java", "-Dexec.mainClass=app2.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir)
            util.check_ouput('[{"key":"value"},81,true]', out)
            util.check_ouput("hello java", out)
            assert return_code == 0

            cmd = app2_mvnw_cmd + ["-Pnative", "package"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir)
            assert return_code == 0, out

            out, return_code = util.run_cmd([os.path.join(app2_dir, "target", "app2"), "-Dorg.graalvm.python.vfs.allow_multiple=true"], self.env, cwd=app2_dir)
            util.check_ouput('[{"key":"value"},81,true]', out)
            util.check_ouput("hello java", out)
            assert return_code == 0, out


    @util.skip_on_windows("ujson installation broken on Windows")
    def test_multiple_vfs_incompat_libs_error(self):
        with util.TemporaryTestDirectory() as tmpdir:
            app1_dir, app1_mvnw_cmd, app2_dir, app2_mvnw_cmd = \
                self._prepare_multi_project(tmpdir,
                                            "prepare_venv_old_ujson_pom.xml",
                                            "merged_vfs_ujson_pom.xml")

            out, return_code = util.run_cmd(app1_mvnw_cmd + ['package', 'install'], self.env, cwd=app1_dir)
            util.check_ouput("BUILD SUCCESS", out)

            out, return_code = util.run_cmd(app2_mvnw_cmd + ['package'], self.env, cwd=app2_dir)
            util.check_ouput("BUILD SUCCESS", out)

            # Allow multiple VFS sources
            os.remove(os.path.join(app2_dir, "src", "main", "resources", "org.graalvm.python.vfs", "src", "hello.py"))

            cmd = app2_mvnw_cmd + ["-Dorg.graalvm.python.vfs.allow_multiple=true", "clean", "package", "exec:java", "-Dexec.mainClass=app2.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir)
            util.check_ouput("Package 'ujson' is installed in different versions", out)
            util.check_ouput("5.10.0", out)
            util.check_ouput("5.9.0", out)
            assert return_code != 0


    def test_multiple_namespaced_vfs(self):
        if not util.native_image_all():
            self.skipTest("native-image tests disabled")
        with util.TemporaryTestDirectory() as tmpdir:
            # Setup: app2 with default vfs location depends on app1, which has namespaced vfs
            # We should be able to load and execute the "hello.py" script from both libraries within one Java app
            app1_dir, app1_mvnw_cmd, app2_dir, app2_mvnw_cmd = \
                self._prepare_multi_project(tmpdir,
                                            "namespaced_venv.xml",
                                            "namespaced_venv_user.xml")

            util.replace_main_body(os.path.join(app2_dir, "src", "main", "java", "app2", "GraalPy.java"),
                             """
                            org.graalvm.python.embedding.VirtualFileSystem vfs =
                              org.graalvm.python.embedding.VirtualFileSystem.newBuilder()
                                    .resourceDirectory("GRAALPY-VFS/org.graalvm.python.tests/app1")
                                    .build();
                            try (Context context1 = Context.newBuilder().allowHostAccess(HostAccess.ALL).allowCreateThread(true)
                                   .allowNativeAccess(true).allowPolyglotAccess(PolyglotAccess.ALL)
                                   .apply(GraalPyResources.forVirtualFileSystem(VirtualFileSystem.create()))
                                   .extendIO(IOAccess.NONE, io -> io.allowHostSocketAccess(true)).build();
                                 Context context2 = Context.newBuilder().allowHostAccess(HostAccess.ALL).allowCreateThread(true)
                                   .allowNativeAccess(true).allowPolyglotAccess(PolyglotAccess.ALL)
                                   .apply(GraalPyResources.forVirtualFileSystem(vfs))
                                   .extendIO(IOAccess.NONE, io -> io.allowHostSocketAccess(true)).build()) {
                                int index = 0;
                                for (Context ctx: new Context[] {context1, context2}) {
                                    ctx.eval("python", "import hello");
                                    Value pyHelloClass = ctx.getPolyglotBindings().getMember("PyHello");
                                    Value pyHello = pyHelloClass.newInstance();
                                    Hello hello = pyHello.as(Hello.class);
                                    System.out.print("" + index++ + ": ");
                                    hello.hello("java");
                                }
                            }
                            """)

            util.replace_in_file(os.path.join(app2_dir, "src", "main", "resources", "org.graalvm.python.vfs", "src", "hello.py"),
                                 'colored("hello "', 'colored("Hi there "')

            vfs_parent_dir = os.path.join(app1_dir, "src", "main", "resources", "GRAALPY-VFS", "org.graalvm.python.tests")
            os.makedirs(vfs_parent_dir, exist_ok=True)
            shutil.move(os.path.join(app1_dir, "src", "main", "resources", "org.graalvm.python.vfs"), os.path.join(vfs_parent_dir, "app1"))

            log = Logger()
            out, return_code = util.run_cmd(app1_mvnw_cmd + ['package', 'install'], self.env, cwd=app1_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)

            cmd = app2_mvnw_cmd + ["package", "exec:java", "-Dexec.mainClass=app2.GraalPy"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir, logger=log)
            util.check_ouput("0: Hi there java", out, logger=log)
            util.check_ouput("1: hello java", out, logger=log)
            assert return_code == 0, log

            cmd = app2_mvnw_cmd + ["-Pnative", "package"]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir, logger=log)
            assert return_code == 0, log

            out, return_code = util.run_cmd(os.path.join(app2_dir, "target", "app2"), self.env, cwd=app2_dir, logger=log)
            util.check_ouput("0: Hi there java", out, logger=log)
            util.check_ouput("1: hello java", out, logger=log)
            assert return_code == 0, log


    def test_requirements_txt_packages(self):
      with util.TemporaryTestDirectory() as dir:
        target_name = "requirements_packages"
        target_dir = os.path.join(str(dir), target_name)
        pom_template = os.path.join(
            os.path.dirname(__file__),
            "prepare_venv_requirements_pom.xml",
        )
        self.generate_app(dir, target_dir, target_name, pom_template)

        requirements_txt = os.path.join(target_dir, "requirements.txt")
        if not os.path.exists(requirements_txt):
          with open(requirements_txt, "w", encoding="utf-8") as f:
            f.write("termcolor==2.4.0\n")

        mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)

        cmd = mvnw_cmd + ["process-resources"]
        out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
        util.check_ouput("BUILD SUCCESS", out)
        assert return_code == 0

        lock_file = os.path.join(target_dir, "graalpy.lock")
        assert not os.path.exists(lock_file), "lock-file must NOT exist for requirements.txt mode"
        cmd = mvnw_cmd + ["package", "-DmainClass=it.pkg.GraalPy"]
        out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
        util.check_ouput("BUILD SUCCESS", out)
        assert return_code == 0

        cmd = mvnw_cmd + ["exec:java", "-Dexec.mainClass=it.pkg.GraalPy"]
        out, return_code = util.run_cmd(cmd, self.env, cwd=target_dir)
        util.check_ouput("hello java", out)
        util.check_ouput("BUILD SUCCESS", out)
        assert return_code == 0


    def test_packages_trimming(self):
        with util.TemporaryTestDirectory() as tmpdir:
            target_name = "packages_trimming_test"
            target_dir = os.path.join(str(tmpdir), target_name)
            self.generate_app(tmpdir, target_dir, target_name)

            pom = os.path.join(target_dir, "pom.xml")
            # Add empty and whitespace entries around the valid package
            util.replace_in_file(pom, "</packages>", "<package></package><package> </package></packages>")

            mvnw_cmd = util.get_mvn_wrapper(target_dir, self.env)
            out, return_code = util.run_cmd(mvnw_cmd + ["process-resources"], self.env, cwd=target_dir)
            util.check_ouput("BUILD SUCCESS", out)
            # Sanity: ensure install was attempted from inline packages
            util.check_ouput("pip install", out)
            assert return_code == 0


    def test_plain_java_multiple_custom_vfs(self):
        with util.TemporaryTestDirectory() as tmpdir:
            group_id = "org.graalvm.python.tests.plain"
            version = "1.0-SNAPSHOT"
            log = Logger()

            def copy_mvnw(dst_dir: str):
                mvnw_dir_local = os.path.join(os.path.dirname(__file__), "mvnw")
                shutil.copy(os.path.join(mvnw_dir_local, "mvnw"), os.path.join(dst_dir, "mvnw"))
                shutil.copy(os.path.join(mvnw_dir_local, "mvnw.cmd"), os.path.join(dst_dir, "mvnw.cmd"))
                shutil.copytree(os.path.join(mvnw_dir_local, ".mvn"), os.path.join(dst_dir, ".mvn"))
                return util.get_mvn_wrapper(dst_dir, self.env)

            def generate_pom_xml(path, artifact_id: str, deps):
                # deps: list of (groupId, artifactId, versionOrNone)
                deps_xml = []
                for g, a, v in deps:
                    deps_xml.append(textwrap.dedent(f"""
                        <dependency>
                          <groupId>{g}</groupId>
                          <artifactId>{a}</artifactId>
                          <version>{v}</version>
                        </dependency>
                    """))
                deps_joined = "\n".join(deps_xml)
                content = textwrap.dedent(f"""\
                    <project xmlns="http://maven.apache.org/POM/4.0.0"
                             xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
                             xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
                      <modelVersion>4.0.0</modelVersion>
                      <groupId>{group_id}</groupId>
                      <artifactId>{artifact_id}</artifactId>
                      <version>{version}</version>
                      <name>{artifact_id}</name>
                      <properties>
                        <maven.compiler.release>21</maven.compiler.release>
                      </properties>
                      <dependencies>
                        {deps_joined}
                      </dependencies>
                      <build>
                        <plugins>
                          <plugin>
                            <groupId>org.apache.maven.plugins</groupId>
                            <artifactId>maven-compiler-plugin</artifactId>
                            <version>3.11.0</version>
                            <configuration>
                              <release>${{maven.compiler.release}}</release>
                            </configuration>
                          </plugin>
                        </plugins>
                      </build>
                    </project>
                """)
                with open(path, "w") as f:
                    f.write(content)
                util.patch_pom_repositories(path)

            # App1: plain Java library with custom VFS resources
            app1_dir = os.path.join(str(tmpdir), "plain-app1")
            os.makedirs(os.path.join(app1_dir, "src", "main", "java", "app1"), exist_ok=True)
            os.makedirs(os.path.join(app1_dir, "src", "main", "resources", "GRAALPY-CUSTOM-VFS", "src"), exist_ok=True)

            # Minimal code just to produce a .class
            app1_java = os.path.join(app1_dir, "src", "main", "java", "app1", "Dummy.java")
            with open(app1_java, "w") as f:
                f.write(textwrap.dedent("""\
                    package app1;
                    public class Dummy { }
                """))

            app1_txt = os.path.join(app1_dir, "src", "main", "resources", "GRAALPY-CUSTOM-VFS", "src", "app1.txt")
            with open(app1_txt, "w") as f:
                f.write("APP1_CONTENT")

            app1_fileslist = os.path.join(app1_dir, "src", "main", "resources", "GRAALPY-CUSTOM-VFS", "fileslist.txt")
            with open(app1_fileslist, "w") as f:
                f.write("/GRAALPY-CUSTOM-VFS/\n")
                f.write("/GRAALPY-CUSTOM-VFS/src/\n")
                f.write("/GRAALPY-CUSTOM-VFS/src/app1.txt\n")

            generate_pom_xml(
                os.path.join(app1_dir, "pom.xml"),
                artifact_id="plain-app1",
                deps=[
                    ("org.graalvm.python", "python-embedding", self.graalvmVersion),
                ]
            )

            app1_mvnw_cmd = copy_mvnw(app1_dir)
            out, return_code = util.run_cmd(app1_mvnw_cmd + ["package", "install"], self.env, cwd=app1_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)
            assert return_code == 0, log

            # App2: plain Java app depending on app1, sets up VFS root "GRAALPY-CUSTOM-VFS"
            app2_dir = os.path.join(str(tmpdir), "plain-app2")
            os.makedirs(os.path.join(app2_dir, "src", "main", "java", "app2"), exist_ok=True)
            os.makedirs(os.path.join(app2_dir, "src", "main", "resources", "GRAALPY-CUSTOM-VFS", "src"), exist_ok=True)

            app2_java = os.path.join(app2_dir, "src", "main", "java", "app2", "GraalPyPlain.java")
            with open(app2_java, "w") as f:
                f.write(textwrap.dedent("""\
                    package app2;

                    import org.graalvm.polyglot.Context;
                    import org.graalvm.python.embedding.GraalPyResources;
                    import org.graalvm.python.embedding.VirtualFileSystem;

                    public class GraalPyPlain {
                        public static void main(String[] args) {
                            System.out.println("APP START");
                            VirtualFileSystem vfs = VirtualFileSystem.newBuilder()
                                    .resourceDirectory("GRAALPY-CUSTOM-VFS")
                                    .build();
                            String path1 = java.nio.file.Paths.get(vfs.getMountPoint(), "src", "app1.txt").toString();
                            String path2 = java.nio.file.Paths.get(vfs.getMountPoint(), "src", "app2.txt").toString();
                            try (Context context = Context.newBuilder().apply(GraalPyResources.forVirtualFileSystem(vfs)).build()) {
                                context.eval("python", "def read_vfs_file(path): import os; print(open(path, 'r').read().strip())");
                                var readVfsFile = context.getBindings("python").getMember("read_vfs_file");
                                readVfsFile.execute(path1);
                                readVfsFile.execute(path2);
                            }
                            System.out.println("APP END");
                        }
                    }
                """))

            app2_txt = os.path.join(app2_dir, "src", "main", "resources", "GRAALPY-CUSTOM-VFS", "src", "app2.txt")
            with open(app2_txt, "w") as f:
                f.write("APP2_CONTENT")

            app2_fileslist = os.path.join(app2_dir, "src", "main", "resources", "GRAALPY-CUSTOM-VFS", "fileslist.txt")
            with open(app2_fileslist, "w") as f:
                f.write("/GRAALPY-CUSTOM-VFS/\n")
                f.write("/GRAALPY-CUSTOM-VFS/src/\n")
                f.write("/GRAALPY-CUSTOM-VFS/src/app2.txt\n")

            generate_pom_xml(
                os.path.join(app2_dir, "pom.xml"),
                artifact_id="plain-app2",
                deps=[
                    ("org.graalvm.python", "python-embedding", self.graalvmVersion),
                    (group_id, "plain-app1", version),
                ]
            )

            app2_mvnw_cmd = copy_mvnw(app2_dir)
            out, return_code = util.run_cmd(app2_mvnw_cmd + ["package"], self.env, cwd=app2_dir, logger=log)
            util.check_ouput("BUILD SUCCESS", out, logger=log)
            assert return_code == 0, log

            # Run app2, enabling multiple VFS merging and reading both files
            cmd = app2_mvnw_cmd + [
                "-Dorg.graalvm.python.vfs.allow_multiple=true",
                "exec:java",
                "-Dexec.mainClass=app2.GraalPyPlain"
            ]
            out, return_code = util.run_cmd(cmd, self.env, cwd=app2_dir, logger=log)

            app_out = re.findall(r'APP START(.*?)APP END', out, flags=re.DOTALL)
            assert app_out, f"Did not find expected 'APP START'/'APP END' in the output.\n{log}"
            assert "WARN" not in app_out, log
            util.check_ouput("APP1_CONTENT", out, logger=log)
            util.check_ouput("APP2_CONTENT", out, logger=log)
            assert return_code == 0, log


if __name__ == "__main__":
    run_path = os.path.join(os.path.abspath(__file__), 'run.py')
    print(f"Run this file using the run.py driver ({run_path})")
