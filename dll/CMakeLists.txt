# nfsplus_dds.dll: the texture converter, the livery check and the unwrap of the NFS+ Toolkit. Windows, Visual Studio 2022.
#
#   cmake -S dll -B build -A x64
#   cmake --build build --config Release
#
# The build copies the DLL into the folder nfsplus_toolkit.
cmake_minimum_required(VERSION 3.21)
project(nfsplus_dds LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

include(FetchContent)
FetchContent_Declare(bc7enc
    GIT_REPOSITORY https://github.com/richgel999/bc7enc.git
    GIT_TAG f66c2e489b07138f2673a2fb3d27c1aa1d565c48
    SOURCE_SUBDIR no-cmake)
FetchContent_Declare(stb
    GIT_REPOSITORY https://github.com/nothings/stb.git
    GIT_TAG a7d4c2175630e1ea5b6f8dd00ab96fed0b97b96d
    SOURCE_SUBDIR no-cmake)
FetchContent_MakeAvailable(bc7enc stb)

add_library(nfsplus_dds SHARED nfsplus_dds.cpp nfsplus_livery.cpp nfsplus_unroll.cpp dds_pack.cpp livery_layout.cpp
    ${bc7enc_SOURCE_DIR}/bc7enc.c ${bc7enc_SOURCE_DIR}/bc7decomp.cpp)
target_include_directories(nfsplus_dds PRIVATE ${bc7enc_SOURCE_DIR} ${stb_SOURCE_DIR})
target_compile_definitions(nfsplus_dds PRIVATE UNICODE _UNICODE)
target_link_libraries(nfsplus_dds PRIVATE windowscodecs ole32)
target_link_options(nfsplus_dds PRIVATE /Brepro)
add_custom_command(TARGET nfsplus_dds POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different
    $<TARGET_FILE:nfsplus_dds> ${CMAKE_CURRENT_SOURCE_DIR}/../nfsplus_toolkit/nfsplus_dds.dll)
