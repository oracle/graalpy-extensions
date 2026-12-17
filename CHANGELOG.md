# GraalPy Extensions Changelog

This changelog summarizes user-observable changes in GraalPy Extensions
artifacts released to Maven Central.

For releases prior to 25.0.0, GraalPy Extensions were part of
GraalPy itself; those changes are recorded in the
[GraalPy changelog](https://github.com/oracle/graalpython/blob/master/CHANGELOG.md)
under the "GraalPy Embedding" section.

## 25.7

* The Maven and Gradle plugins now accept lockfiles containing version ranges
  such as `python-dateutil>=2.1,<3.0.0`. Existing lockfiles with these ranges
  can be used without regeneration. [#87](https://github.com/oracle/graalpy-extensions/issues/87)

## 25.3

* BouncyCastle is no longer pulled in transitively by the GraalPy embedding
libraries or build tools on JDKs newer than 25. From JDK 25 onwards, the
built-in security providers offer everything except legacy RSA, DSA, and EC
private key formats. Applications that need to support these must explicitly
add `org.graalvm.python:python-bouncycastle-support`.

  Maven:

  ```xml
  <dependency>
    <groupId>org.graalvm.python</groupId>
    <artifactId>python-bouncycastle-support</artifactId>
    <version>${graalpy.version}</version>
    <scope>runtime</scope>
  </dependency>
  ```

  Gradle:

  ```groovy
  dependencies {
      runtimeOnly("org.graalvm.python:python-bouncycastle-support:${graalPyVersion}")
  }
  ```

## 25.2

* Fix JVM proxy properties parsing. Issue reported at https://github.com/graalvm/graal-languages-demos/issues/75.

## 25.1

* `VirtualFileSystem` can now be configured with a custom `ClassLoader` for
resource lookup. The existing `resourceLoadingClass(Class<?>)` builder method
now delegates to the class loader of the supplied class.

* `GraalPyResources` now provides `forVirtualFileSystem(VirtualFileSystem)` and
`forExternalDirectory(Path)` resource configurations that can be applied to an
existing `Context.Builder` with `Context.Builder.apply(...)`. The older
`createContext()` and `contextBuilder(...)` factory methods are deprecated and
include migration snippets in the API reference documentation.

* API reference documentation for the embedding module is now published at
[oracle.github.io/graalpy-extensions](https://oracle.github.io/graalpy-extensions/latest/org.graalvm.python.embedding/module-summary.html).

* `VirtualFileSystem` preserves explicit POSIX file and directory permissions
when extracting VFS resources from metadata and `fileslist`.

* GraalPy Maven plugin supports configuration of Python dependencies via
external `requirements.txt` file as an alternative to specifying those
dependencies in `pom.xml` (#30). See the [documentation](https://github.com/oracle/graalpython/blob/e41e01aa69144b9d9adf5526cd96ffedc6d502c9/docs/user/Embedding-Build-Tools.md#using-requirementstxt)
for more details.

* Fixed unnecessary eager reads in `VirtualFileSystem`: files are no longer
read into memory unless required (#49). This avoids unnecessary
`OutOfMemoryError`s when working with large files.

* Fixed runtime use of Python files precompiled during package installation by
the Maven and Gradle plugins (#51). Previously, a modification-time check caused
those files to be ignored at runtime.

## 25.0.2

* `VirtualFileSystem` now supports directory layouts that do not include a
`venv` directory (#48). This is intended for advanced users who manually create
the virtual file system or use custom tools instead of the official GraalPy
Maven and Gradle plugins.

* `VirtualFileSystem` no longer installs its own
`java.util.logging.ConsoleHandler` (#48). Users should configure
`java.util.logging` through the standard Java logging mechanisms.

## 25.0.1

* GraalPy Extensions artifacts now target Java 17.

## 25.0.0

* Initial standalone GraalPy Extensions release. The embedding library, Maven
plugin, Gradle plugin, Maven archetype, and JBang integration moved out of the
GraalPy repository into this project.
