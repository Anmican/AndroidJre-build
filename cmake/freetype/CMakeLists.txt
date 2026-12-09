cmake_minimum_required(VERSION 3.22)
project(AndroidJreFreetype C)

if(NOT ANDROID OR NOT ANDROID_ABI STREQUAL "arm64-v8a")
    message(FATAL_ERROR "Expected Android arm64-v8a toolchain")
endif()

set(FREETYPE_SOURCE_DIR "" CACHE PATH "Path to extracted FreeType source tree")
if(NOT EXISTS "${FREETYPE_SOURCE_DIR}/CMakeLists.txt")
    message(FATAL_ERROR "FREETYPE_SOURCE_DIR is invalid: ${FREETYPE_SOURCE_DIR}")
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_SHARED_LINKER_FLAGS "${CMAKE_SHARED_LINKER_FLAGS} -Wl,-z,max-page-size=16384 -Wl,--no-undefined")

set(BUILD_SHARED_LIBS ON CACHE BOOL "" FORCE)
foreach(dependency ZLIB BZIP2 PNG HARFBUZZ BROTLI)
    set(FT_DISABLE_${dependency} ON CACHE BOOL "" FORCE)
endforeach()

add_subdirectory("${FREETYPE_SOURCE_DIR}" freetype EXCLUDE_FROM_ALL)
set_target_properties(freetype PROPERTIES VERSION "" SOVERSION "")

install(TARGETS freetype LIBRARY DESTINATION lib)
