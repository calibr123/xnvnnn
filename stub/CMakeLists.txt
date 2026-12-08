cmake_minimum_required(VERSION 3.20)
project(ollstub CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

if(NOT MSVC)
  message(FATAL_ERROR "MSVC toolchain required")
endif()

add_executable(stub stub.cpp)

target_compile_definitions(stub PRIVATE UNICODE _UNICODE WIN32_LEAN_AND_MEAN NOMINMAX)
target_compile_options(stub PRIVATE /W4 /permissive- /EHsc /O2 /GS-)
target_link_libraries(stub PRIVATE shell32 user32)

set_target_properties(stub PROPERTIES
  LINK_FLAGS "/SUBSYSTEM:WINDOWS"
  OUTPUT_NAME "stub")
